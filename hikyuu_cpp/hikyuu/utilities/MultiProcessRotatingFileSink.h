/*
 * MultiProcessRotatingFileSink.h
 *
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-28
 *      Author: fasiondog
 */

#pragma once
#ifndef HIKYUU_UTILITIES_MULTIPROCESSROTATINGFILESINK_H_
#define HIKYUU_UTILITIES_MULTIPROCESSROTATINGFILESINK_H_

#include <atomic>
#include <cstddef>
#include <memory>
#include <mutex>
#include <string>
#include <spdlog/sinks/sink.h>

#ifndef HKU_UTILS_API
#define HKU_UTILS_API
#endif

namespace hku {

/**
 * Rotating file sink that is safe for multiple processes writing the same log file: writes and
 * rotation are serialized by a cross-process lock file ("<filename>.lock"), and the log file is
 * opened only while writing a record. The rotated file names follow spdlog's rotating_file_sink.
 */
class HKU_UTILS_API MultiProcessRotatingFileSink : public spdlog::sinks::sink {
public:
    /**
     * @param filename the log file name
     * @param maxSize the maximum size of one log file in bytes (cannot be zero)
     * @param maxFiles the maximum number of rotated files to keep
     */
    MultiProcessRotatingFileSink(std::string filename, std::size_t maxSize, std::size_t maxFiles);
    ~MultiProcessRotatingFileSink() override = default;

    void log(const spdlog::details::log_msg& msg) override;
    void flush() override;
    void set_pattern(const std::string& pattern) override;
    void set_formatter(std::unique_ptr<spdlog::formatter> sinkFormatter) override;

    /** Get the log file name */
    const std::string& filename() const noexcept {
        return m_filename;
    }

    /** Get the maximum size of one log file in bytes */
    std::size_t maxSize() const noexcept {
        return m_maxSize;
    }

    /** Get the maximum number of rotated files to keep */
    std::size_t maxFiles() const noexcept {
        return m_maxFiles;
    }

private:
    void append(const char* data, std::size_t size, bool allowRotate);
    void rotate();
    std::string rotatedFilename(std::size_t index) const;

    std::string m_filename;
    std::size_t m_maxSize;
    std::size_t m_maxFiles;
    std::mutex m_mutex;  // Protects m_formatter and serializes the threads of this process
    std::unique_ptr<spdlog::formatter> m_formatter;
    std::atomic<bool> m_lockErrorLogged{false};
};

}  // namespace hku

#endif  // HIKYUU_UTILITIES_MULTIPROCESSROTATINGFILESINK_H_
