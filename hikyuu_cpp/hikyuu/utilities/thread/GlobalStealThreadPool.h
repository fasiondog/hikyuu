/*
 * GlobalStealThreadPool.h
 *
 *  Copyright (c) 2019 hikyuu.org
 *
 *  Created on: 2019-9-16
 *      Author: fasiondog
 */

#pragma once

#include <future>
#include <thread>
#include <vector>
#include "ThreadSafeQueue.h"
#include "WorkStealQueue.h"
#include "InterruptFlag.h"
#include "../Log.h"
#include "../cppdef.h"

#ifdef __GNUC__
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wsign-compare"
#endif

#ifndef HKU_UTILS_API
#define HKU_UTILS_API
#endif

namespace hku {

/**
 * @brief Distributed stealing thread pool
 * @note It is mainly used in the recursive case where a task creates further tasks and adds them to
 *       the thread pool; otherwise an ordinary thread pool is recommended
 * @details
 * @ingroup ThreadPool
 */
class HKU_UTILS_API GlobalStealThreadPool {
public:
    /**
     * Default constructor, it creates the number of the threads equal to the number of the CPUs of
     * the current system
     */
    GlobalStealThreadPool() : GlobalStealThreadPool(std::thread::hardware_concurrency()) {}

    /**
     * Constructor, it creates the given number of the threads
     * @param n the given number of the threads
     * @param until_empty it stops running automatically when the task queue is empty
     */
    explicit GlobalStealThreadPool(size_t n, bool until_empty = true)
    : m_done(false), m_worker_num(n), m_running_until_empty(until_empty), m_sleep_count(0) {
        try {
            m_interrupt_flags.resize(m_worker_num, nullptr);
            for (int i = 0; i < m_worker_num; i++) {
                // Create the worker threads and their task queues
                m_queues.emplace_back(new WorkStealQueue);
            }
            // The threads are started after all the thread resources have been initialized
            for (int i = 0; i < m_worker_num; i++) {
                m_threads.emplace_back(&GlobalStealThreadPool::worker_thread, this, i);
            }
        } catch (...) {
            m_done.store(true, std::memory_order_release);
            // Wake up and join the already started worker threads before the members are
            // destroyed, otherwise the workers would access the destroyed members
            m_cv.notify_all();
            size_t started = m_threads.size();
            for (size_t i = 0; i < started; i++) {
                if (m_threads[i].joinable()) {
                    m_threads[i].join();
                }
            }
            throw;
        }
    }

    /**
     * Destructor, it waits and blocks until all the tasks in the thread pool are finished
     */
    ~GlobalStealThreadPool() {
        if (!m_done.load(std::memory_order_acquire)) {
            join();
        }
    }

    /** Get the number of the worker threads */
    size_t worker_num() const {
        return m_worker_num;
    }

    /** Get the number of the currently sleeping worker threads */
    int sleep_count() const {
        return m_sleep_count.load(std::memory_order_acquire);
    }

    /**
     * Intelligently wake up the sleeping threads
     * It adaptively judges whether a wake-up is needed according to the current number of the
     * remaining tasks and the number of the sleeping threads
     * @return the number of the actually woken threads
     */
    int wake_up() {
        HKU_IF_RETURN(m_done.load(std::memory_order_acquire), 0);
        int sleeping_count = m_sleep_count.load(std::memory_order_acquire);
        if (sleeping_count <= 0) {
            return 0;
        }

        // Get the current number of the remaining tasks
        size_t remaining_tasks = remain_task_count();
        if (remaining_tasks == 0) {
            // There is no remaining task, no wake-up is needed
            return 0;
        }

        // The intelligent wake-up strategy:
        // 1. If the number of the tasks is greater than or equal to the number of the sleeping
        //    threads, use notify_all to wake up all the threads (more efficient)
        // 2. If the number of the tasks is less than the number of the sleeping threads, wake up
        //    precisely the needed number of the threads
        int threads_to_wake = 0;
        if (remaining_tasks >= static_cast<size_t>(sleeping_count)) {
            // The tasks are sufficient, use notify_all to wake up all the sleeping threads (better
            // performance)
            m_cv.notify_all();
            threads_to_wake = sleeping_count;
        } else {
            // There are few tasks, wake up precisely as needed
            threads_to_wake = static_cast<int>(remaining_tasks);
            // Ensure that at least one thread is woken up to handle the task
            threads_to_wake = std::max(threads_to_wake, 1);

            // Wake up precisely the given number of the threads
            for (int i = 0; i < threads_to_wake; ++i) {
                m_cv.notify_one();
            }
        }

        return threads_to_wake;
    }

    /** Number of the remaining tasks */
    size_t remain_task_count() const {
        if (m_done.load(std::memory_order_acquire)) {
            return 0;
        }
        size_t total = m_master_work_queue.size();
        for (size_t i = 0; i < m_worker_num; i++) {
            total += m_queues[i]->size();
        }
        return total;
    }

    /** Whether the current thread is a worker thread */
    static bool is_work_thread() {
        return local_work_queue() != nullptr;
    }

    /** Drop the per-thread pool state inherited by a forked child: it belongs to parent workers
     * that fork no longer keeps, and a leftover stop flag would make the child's first submit throw
     */
    static void reset_thread_local_state() {
        local_work_queue() = nullptr;
        thread_index() = -1;
        thread_id() = std::thread::id();
        thread_need_stop() = InterruptFlag();
    }

    /** The type of the corresponding future returned after submitting a task to the thread pool */
    template <typename ResultType>
    using task_handle = std::future<ResultType>;

#ifdef _MSC_VER
#pragma warning(push)
#pragma warning(disable : 4996)
#endif

    /** Submit a task to the thread pool */
    template <typename FunctionType>
    auto submit(FunctionType&& f) {
        if (thread_need_stop().isSet() || m_done.load(std::memory_order_acquire)) {
            throw std::logic_error(
              "You can't submit a task to the stopped GlobalStealThreadPool!!");
        }

        // The counter is incremented before the task is pushed so that join() can observe an
        // in-flight task even while it is between pop and execution. A second shutdown check after
        // the increment guards against the race where join() flips m_done right before the push.
        m_running_task_count.fetch_add(1, std::memory_order_relaxed);
        if (thread_need_stop().isSet() || m_done.load(std::memory_order_acquire)) {
            _releaseRunningTask();
            throw std::logic_error(
              "You can't submit a task to the stopped GlobalStealThreadPool!!");
        }

        typedef typename std::invoke_result<FunctionType>::type result_type;
        std::packaged_task<result_type()> task(std::forward<FunctionType>(f));
        task_handle<result_type> res(task.get_future());

        try {
            std::thread::id id = std::this_thread::get_id();
            if (local_work_queue() && id == thread_id()) {
                // The local thread tasks enter the queue from the front (recursion becomes a stack)
                local_work_queue()->push_front(std::move(task));
            } else {
                m_master_work_queue.push(std::move(task));
                m_cv.notify_one();
            }
        } catch (...) {
            _releaseRunningTask();
            throw;
        }

        return res;
    }

#ifdef _MSC_VER
#pragma warning(pop)
#endif

    /** Return the end state of the thread pool */
    bool done() const {
        return m_done.load(std::memory_order_acquire);
    }

    /**
     * It waits for every thread to finish the currently executed task and then exits immediately
     */
    void stop() {
        // Serialize with join(): two threads must never join the same worker concurrently
        std::lock_guard<std::mutex> lock(m_join_mutex);
        if (m_done.exchange(true, std::memory_order_acq_rel)) {
            return;
        }

        // Wake a concurrent joiner sleeping on the drain wait (stop discards the queued tasks,
        // so the counter alone would never reach zero)
        {
            std::lock_guard<std::mutex> lk(m_idle_mutex);
            m_idle_cv.notify_all();
        }

        // Reset the sleep count
        m_sleep_count.store(0, std::memory_order_release);

        // At the same time the end task indication is added, so that it can also be terminated when
        // the dll exits. The state change is done under m_cv_mutex so a worker cannot evaluate the
        // wait predicate before m_done becomes visible and then miss the notify (lost wakeup).
        {
            std::lock_guard<std::mutex> lk(m_cv_mutex);
            for (size_t i = 0; i < m_worker_num; i++) {
                if (m_interrupt_flags[i]) {
                    m_interrupt_flags[i]->set();
                }
                m_queues[i]->push_front(FuncWrapper());
            }
        }

        m_cv.notify_all();  // Wake up all the worker threads
        for (size_t i = 0; i < m_worker_num; i++) {
            if (m_threads[i].joinable()) {
                m_threads[i].join();
            }
        }

        m_master_work_queue.clear();
        for (size_t i = 0; i < m_worker_num; i++) {
            m_queues[i]->clear();
        }
        m_threads.clear();
    }

    /**
     * It waits and blocks until all the tasks in the thread pool are finished
     * @note From then on the thread pool cannot be used after the worker threads are ended
     */
    void join() {
        // It instructs every worker thread to stop running when no work task is got
        if (m_running_until_empty) {
            // Sleep-wait until there is no queued nor in-flight task instead of spinning (a long
            // running task would otherwise burn a core for the whole join). The counter already
            // covers queued tasks (incremented at submit time), so a zero counter means the pool
            // is truly idle. stop() discards queued tasks without decrementing the counter, so
            // m_done must also break the wait (stop notifies m_idle_cv when it sets m_done).
            std::unique_lock<std::mutex> lk(m_idle_mutex);
            m_idle_cv.wait(lk, [this] {
                return m_done.load(std::memory_order_acquire) ||
                       m_running_task_count.load(std::memory_order_acquire) == 0;
            });
        }

        // Serialize with other join()/stop() calls: the workers must be joined exactly once
        std::lock_guard<std::mutex> lock(m_join_mutex);
        if (m_done.load(std::memory_order_acquire)) {
            return;
        }

        m_done.store(true, std::memory_order_release);

        // Wake a concurrent joiner sleeping on the drain wait
        {
            std::lock_guard<std::mutex> lk(m_idle_mutex);
            m_idle_cv.notify_all();
        }

        // The state change and the sentinel pushes are done under m_cv_mutex so a worker cannot
        // evaluate the wait predicate before m_done becomes visible and then miss the notify
        // (lost wakeup).
        {
            std::lock_guard<std::mutex> lk(m_cv_mutex);
            if (m_running_until_empty) {
                for (size_t i = 0; i < m_worker_num; i++) {
                    if (m_interrupt_flags[i]) {
                        m_interrupt_flags[i]->set();
                    }
                }
            }

            for (size_t i = 0; i < m_worker_num; i++) {
                m_master_work_queue.push(FuncWrapper());
            }
        }

        // Wake up all the worker threads
        m_cv.notify_all();

        // Wait for the threads to be finished
        for (size_t i = 0; i < m_worker_num; i++) {
            if (m_threads[i].joinable()) {
                m_threads[i].join();
            }
        }

        m_done.store(true, std::memory_order_release);
        m_master_work_queue.clear();
        for (size_t i = 0; i < m_worker_num; i++) {
            m_queues[i]->clear();
        }
        m_threads.clear();
    }

    struct ExecutorWrapper {
        GlobalStealThreadPool* pool;
        template <typename Function>
        void execute(Function f) {
            pool->submit(std::move(f));
        }
    };

    /** Coroutine executor */
    ExecutorWrapper executor() {
        return ExecutorWrapper{this};
    }

public:
    /**
     * Try to run one task that is available now
     * @param local_only skip the queues the other threads can reach as well, so that the caller
     *        only runs the tasks that no one else can take over (the ones it submitted itself)
     */
    bool run_available_task_once(bool local_only = false) {
        HKU_IF_RETURN(m_done.load(std::memory_order_acquire) || thread_need_stop().isSet(), false);
        bool task_run = false;
        task_type task;
        if (local_work_queue()) {
            if (pop_task_from_local_queue(task)) {
                if (!task.isNullTask()) {
                    RunningTaskGuard guard(*this);
                    task();
                    task_run = true;
                } else {
                    thread_need_stop().set();
                }
            } else if (!local_only && pop_task_from_other_thread_queue(task)) {
                RunningTaskGuard guard(*this);
                task();
                task_run = true;
            } else if (!local_only && pop_task_from_master_queue(task)) {
                if (!task.isNullTask()) {
                    RunningTaskGuard guard(*this);
                    task();
                    task_run = true;
                } else {
                    thread_need_stop().set();
                }
            }
        } else if (!local_only && pop_task_from_master_queue(task)) {
            if (!task.isNullTask()) {
                RunningTaskGuard guard(*this);
                task();
                task_run = true;
            }
        }
        return task_run;
    }

private:
    typedef FuncWrapper task_type;

    // Balances the increment done in submit(). Wakes a joiner sleeping on the drain wait when
    // the last in-flight task finishes. The notify is done under m_idle_mutex so it cannot slip
    // through the window between the waiter's predicate evaluation and its blocking.
    void _releaseRunningTask() {
        if (m_running_task_count.fetch_sub(1, std::memory_order_relaxed) == 1) {
            std::lock_guard<std::mutex> lk(m_idle_mutex);
            m_idle_cv.notify_all();
        }
    }

    // Decrements the in-flight task counter on scope exit. Used to balance the increment done in
    // submit() once a popped task has finished executing (including when it throws).
    struct RunningTaskGuard {
        GlobalStealThreadPool& pool;
        explicit RunningTaskGuard(GlobalStealThreadPool& p) : pool(p) {}
        ~RunningTaskGuard() {
            pool._releaseRunningTask();
        }
    };

    std::atomic_bool m_done;       // The global termination indication of the thread pool
    size_t m_worker_num;           // Number of the worker threads
    bool m_running_until_empty;    // It stops running automatically when the task queue is empty
    std::condition_variable m_cv;  // Semaphore, it blocks the threads and waits when there is no
                                   // task
    std::mutex m_cv_mutex;         // The mutex working together with the semaphore
    std::mutex m_join_mutex;       // Serializes join()/stop() so workers are joined exactly once
    std::mutex m_idle_mutex;       // Pairs with m_idle_cv: join() sleeps here for the pool drain
    std::condition_variable m_idle_cv;
    std::atomic<int> m_sleep_count;  // Sleep count

    std::atomic<size_t> m_running_task_count{0};  // Submitted but not yet finished tasks (queued +
                                                  // in-flight)

    std::vector<InterruptFlag*> m_interrupt_flags;           // Worker thread states
    ThreadSafeQueue<task_type> m_master_work_queue;          // Task queue of the master thread
    std::vector<std::unique_ptr<WorkStealQueue> > m_queues;  // Task queues (one for every worker
                                                             // thread)
    std::vector<std::thread> m_threads;                      // Worker threads

    // Per-thread states. Windows does not allow thread_local data members in a class declared
    // dllexport/dllimport, so function-local thread_local storage is used on all platforms
    static WorkStealQueue*& local_work_queue() {  // Local task queue
        static thread_local WorkStealQueue* queue = nullptr;
        return queue;
    }

    static int& thread_index() {  // The index in the thread pool
        static thread_local int index = -1;
        return index;
    }

    static InterruptFlag& thread_need_stop() {  // The indication for stopping the thread
        static thread_local InterruptFlag need_stop;
        return need_stop;
    }

    static std::thread::id& thread_id() {
        static thread_local std::thread::id id;
        return id;
    }

    void worker_thread(int index) {
        thread_id() = std::this_thread::get_id();
        m_interrupt_flags[index] = &thread_need_stop();
        thread_index() = index;
        local_work_queue() = m_queues[index].get();
        while (!thread_need_stop().isSet() && !m_done.load(std::memory_order_acquire)) {
            run_pending_task();
        }
        local_work_queue() = nullptr;
        m_interrupt_flags[index] = nullptr;
    }

    void run_pending_task() {
        // Take the work task from the local queue first; if there is no local task, take it from
        // the master queue If the task taken from the master queue is an empty task, this thread is
        // considered to be ended; otherwise a task is stolen from the other work queues
        task_type task;
        if (pop_task_from_local_queue(task)) {
            if (!task.isNullTask()) {
                RunningTaskGuard guard(*this);
                task();
            } else {
                thread_need_stop().set();
            }
        } else if (pop_task_from_master_queue(task)) {
            if (!task.isNullTask()) {
                RunningTaskGuard guard(*this);
                task();
            } else {
                thread_need_stop().set();
            }
        } else if (pop_task_from_other_thread_queue(task)) {
            RunningTaskGuard guard(*this);
            task();
        } else {
            // Increase the sleep count before entering the waiting state
            m_sleep_count.fetch_add(1, std::memory_order_acq_rel);

            // std::this_thread::yield();
            std::unique_lock<std::mutex> lk(m_cv_mutex);
            m_cv.wait(lk, [this] {
                return this->m_done.load(std::memory_order_acquire) ||
                       !this->m_master_work_queue.empty() ||
                       (local_work_queue() && !local_work_queue()->empty()) ||
                       has_other_remain_task();
            });

            // Decrease the sleep count after being woken up
            m_sleep_count.fetch_sub(1, std::memory_order_acq_rel);
        }
    }

    bool pop_task_from_master_queue(task_type& task) {
        return m_master_work_queue.try_pop(task);
    }

    // cppcheck-suppress functionStatic  // Suppress the cppcheck suggestion of converting it into a
    // static function
    bool pop_task_from_local_queue(task_type& task) {
        return local_work_queue() && local_work_queue()->try_pop(task);
    }

    bool pop_task_from_other_thread_queue(task_type& task) {
        for (int i = 0; i < m_worker_num; ++i) {
            int index = (thread_index() + i + 1) % m_worker_num;
            if (index != thread_index() && m_queues[index]->try_steal(task)) {
                return true;
            }
        }
        return false;
    }

    bool has_other_remain_task() {
        for (int i = 0; i < m_worker_num; ++i) {
            if (i != thread_index() && m_queues[i] && !m_queues[i]->empty()) {
                return true;
            }
        }
        return false;
    }
};

} /* namespace hku */

#ifdef __GNUC__
#pragma GCC diagnostic pop
#endif
