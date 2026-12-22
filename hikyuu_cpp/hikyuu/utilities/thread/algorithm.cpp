/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-01-16
 *      Author: fasiondog
 */

// pthread_getattr_np is a GNU extension and needs the feature macro before any system header
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif

#include "algorithm.h"

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <pthread.h>
#include <sys/resource.h>
#endif

namespace hku {

std::unique_ptr<GlobalStealThreadPool> global_steal_thread_pool;

namespace {

size_t g_configured_work_num = 0;

size_t default_work_num() {
    size_t cpu_num = std::thread::hardware_concurrency();
    return cpu_num == 0 ? 1 : cpu_num;
}

#if !defined(_WIN32)
// Set when the parent owned a pool, so only a forked child rebuilds one on its own; a never
// initialized pool keeps reporting as missing
bool g_rebuild_after_fork = false;
bool g_atfork_registered = false;

void register_atfork_handler() {
    if (g_atfork_registered) {
        return;
    }
    pthread_atfork(nullptr, nullptr, [] {
        if (global_steal_thread_pool) {
            global_steal_thread_pool.release();
            g_rebuild_after_fork = true;
        }
        GlobalStealThreadPool::reset_thread_local_state();
    });
    g_atfork_registered = true;
}
#endif

// No lock is used: the pool is meant to be created before use (GlobalInitializer::init runs at load
// time), so the only later creation is the one a fork child performs on its first parallel call,
// which happens while that child is still single-threaded
GlobalStealThreadPool* create_pool(size_t work_num) {
    g_configured_work_num = work_num;
#if !defined(_WIN32)
    g_rebuild_after_fork = false;
    register_atfork_handler();
#endif
    global_steal_thread_pool = std::make_unique<GlobalStealThreadPool>(work_num, false);
    return global_steal_thread_pool.get();
}

}  // namespace

void HKU_UTILS_API init_global_task_group(size_t work_num) {
    if (!global_steal_thread_pool) {
        create_pool(work_num == 0 ? default_work_num() : work_num);
    }
}

void HKU_UTILS_API release_global_task_group() {
#if !defined(_WIN32)
    g_rebuild_after_fork = false;
#endif
    if (global_steal_thread_pool) {
        global_steal_thread_pool.reset();
    }
}

size_t HKU_UTILS_API get_global_task_group_work_num() {
    return g_configured_work_num;
}

namespace detail {

HKU_UTILS_API GlobalStealThreadPool* create_global_task_group() {
    if (global_steal_thread_pool) {
        return global_steal_thread_pool.get();
    }
#if !defined(_WIN32)
    HKU_IF_RETURN(!g_rebuild_after_fork, nullptr);
    return create_pool(g_configured_work_num);
#else
    return nullptr;
#endif
}

namespace {

struct ThreadStackInfo {
    uintptr_t low = 0;   // The lowest address the stack may grow down to
    size_t size = 0;     // Total stack size of the thread
    bool valid = false;  // false when the stack range cannot be determined
};

ThreadStackInfo queryThreadStack() {
    ThreadStackInfo info;
#if defined(_WIN32)
    // StackBase is the top of the reserved stack, while StackLimit only follows the committed
    // part of it, so the reserved range is taken by walking the whole stack allocation
    const auto* tib = reinterpret_cast<const NT_TIB*>(NtCurrentTeb());
    uintptr_t base = reinterpret_cast<uintptr_t>(tib->StackBase);
    MEMORY_BASIC_INFORMATION region;
    if (base > 0 && VirtualQuery(reinterpret_cast<LPCVOID>(base - 1), &region, sizeof(region))) {
        uintptr_t alloc = reinterpret_cast<uintptr_t>(region.AllocationBase);
        if (alloc != 0 && alloc < base) {
            uintptr_t cur = alloc;
            size_t total = 0;
            bool complete = false;
            while (cur < base) {
                if (!VirtualQuery(reinterpret_cast<LPCVOID>(cur), &region, sizeof(region)) ||
                    reinterpret_cast<uintptr_t>(region.AllocationBase) != alloc ||
                    region.RegionSize == 0) {
                    break;
                }
                total += region.RegionSize;
                cur += region.RegionSize;
                if (cur >= base) {
                    complete = true;
                }
            }
            if (complete) {
                info.low = alloc;
                info.size = total;
                info.valid = true;
            }
        }
    }
#elif defined(__APPLE__)
    void* base = pthread_get_stackaddr_np(pthread_self());
    size_t size = pthread_get_stacksize_np(pthread_self());
    if (base != nullptr && size > 0) {
        info.low = reinterpret_cast<uintptr_t>(base);
        info.size = size;
        info.valid = true;
    }
#else
    pthread_attr_t attr;
    if (pthread_getattr_np(pthread_self(), &attr) == 0) {
        void* base = nullptr;
        size_t size = 0;
        if (pthread_attr_getstack(&attr, &base, &size) == 0 && base != nullptr && size > 0) {
            info.low = reinterpret_cast<uintptr_t>(base);
            info.size = size;
            info.valid = true;
        }
        pthread_attr_destroy(&attr);
    }
    if (!info.valid) {
        struct rlimit limit;
        if (getrlimit(RLIMIT_STACK, &limit) == 0 && limit.rlim_cur > 0) {
            info.size = static_cast<size_t>(limit.rlim_cur);
            info.valid = true;
        }
    }
#endif
    // The probed address must fall inside the reported range; platforms disagree on which end the
    // stack address APIs return, so the window is shifted down a size when it was the top end
    if (info.valid) {
        volatile char probe;
        uintptr_t cur = reinterpret_cast<uintptr_t>(&probe);
        if (cur <= info.low && info.low - cur <= info.size) {
            info.low -= info.size;
        }
        if (cur < info.low || cur >= info.low + info.size) {
            info.valid = false;
        }
    }
    return info;
}

}  // namespace

size_t HKU_UTILS_API remaining_stack_size(size_t* total_size) {
    static thread_local ThreadStackInfo info = queryThreadStack();
    if (total_size != nullptr) {
        *total_size = info.size;
    }
    HKU_IF_RETURN(!info.valid || info.low == 0, 0);
    // The address of a local is a good enough approximation of the current stack pointer
    volatile char probe;
    uintptr_t cur = reinterpret_cast<uintptr_t>(&probe);
    return cur > info.low ? static_cast<size_t>(cur - info.low) : 0;
}

}  // namespace detail

}  // namespace hku
