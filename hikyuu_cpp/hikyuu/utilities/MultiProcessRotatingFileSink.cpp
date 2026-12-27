/*
 * MultiProcessRotatingFileSink.cpp
 *
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-28
 *      Author: fasiondog
 */

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <system_error>
#include <thread>
#include <spdlog/pattern_formatter.h>
#include "MultiProcessRotatingFileSink.h"
#include "hikyuu/utilities/FileLock.h"
#include "hikyuu/utilities/Log.h"
#include "hikyuu/utilities/os.h"

namespace hku {

// Brief backoff only; on timeout or a hard lock failure append unlocked without rotation.
static constexpr int LOCK_MAX_ATTEMPTS = 10;
static constexpr int LOCK_WAIT_MS = 1;

static FileLock::LockState acquireLock(FileLock& fileLock) {
    for (int i = 0; i < LOCK_MAX_ATTEMPTS; ++i) {
        FileLock::LockState state = fileLock.tryLockState(false);
        if (state != FileLock::LockState::BUSY) {
            return state;
        }
        if (i + 1 < LOCK_MAX_ATTEMPTS && LOCK_WAIT_MS > 0) {
            std::this_thread::sleep_for(std::chrono::milliseconds(LOCK_WAIT_MS));
        }
    }
    return FileLock::LockState::BUSY;
}

MultiProcessRotatingFileSink::MultiProcessRotatingFileSink(std::string filename,
                                                           std::size_t maxSize,
                                                           std::size_t maxFiles)
: m_filename(std::move(filename)),
  m_maxSize(maxSize),
  m_maxFiles(maxFiles),
  m_formatter(std::make_unique<spdlog::pattern_formatter>()) {
    if (m_maxSize == 0) {
        throw spdlog::spdlog_ex("MultiProcessRotatingFileSink: maxSize cannot be zero");
    }
}

void MultiProcessRotatingFileSink::log(const spdlog::details::log_msg& msg) {
    // Drop re-entrant records (e.g. renameFile's HKU_ERROR) to avoid a deadlock
    thread_local bool g_inLog = false;
    if (g_inLog) {
        return;
    }
    g_inLog = true;
    struct ResetGuard {
        bool& flag;
        ~ResetGuard() {
            flag = false;
        }
    } guard{g_inLog};

    spdlog::memory_buf_t formatted;
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_formatter->format(msg, formatted);
    }

    FileLock fileLock(m_filename + ".lock");
    FileLock::LockState state = acquireLock(fileLock);
    if (state == FileLock::LockState::FAILED && !m_lockErrorLogged.exchange(true)) {
        HKU_WARN("Failed to lock log file {}, fallback to unlocked append without rotation",
                 m_filename + ".lock");
    }
    append(formatted.data(), formatted.size(), state == FileLock::LockState::LOCKED);
}

void MultiProcessRotatingFileSink::flush() {}

void MultiProcessRotatingFileSink::set_pattern(const std::string& pattern) {
    set_formatter(std::make_unique<spdlog::pattern_formatter>(pattern));
}

void MultiProcessRotatingFileSink::set_formatter(std::unique_ptr<spdlog::formatter> sinkFormatter) {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_formatter = std::move(sinkFormatter);
}

void MultiProcessRotatingFileSink::append(const char* data, std::size_t size, bool allowRotate) {
    if (allowRotate) {
        std::error_code ec;
        std::uintmax_t currentSize = std::filesystem::file_size(HKU_PATH(m_filename), ec);
        if (!ec && currentSize > 0 && currentSize + size > m_maxSize) {
            rotate();
        }
    }

    const std::string path = HKU_PATH(m_filename);
    std::FILE* fp = std::fopen(path.c_str(), "ab");
    if (!fp) {
        return;
    }
    std::fwrite(data, 1, size, fp);
    std::fflush(fp);
    std::fclose(fp);
}

void MultiProcessRotatingFileSink::rotate() {
    if (m_maxFiles == 0) {
        removeFile(m_filename);
        return;
    }

    // Under the lock: log -> log.1, log.1 -> log.2, ..., the last one is dropped
    for (std::size_t i = m_maxFiles; i > 0; --i) {
        const std::string src = rotatedFilename(i - 1);
        if (!existFile(src)) {
            continue;
        }
        if (!renameFile(src, rotatedFilename(i), true)) {
            break;
        }
    }
}

std::string MultiProcessRotatingFileSink::rotatedFilename(std::size_t index) const {
    if (index == 0) {
        return m_filename;
    }

    const auto dotPos = m_filename.find_last_of('.');
    const auto sepPos = m_filename.find_last_of("/\\");
    if (dotPos == std::string::npos || (sepPos != std::string::npos && dotPos < sepPos)) {
        return m_filename + "." + std::to_string(index);
    }
    return m_filename.substr(0, dotPos) + "." + std::to_string(index) + m_filename.substr(dotPos);
}

}  // namespace hku
