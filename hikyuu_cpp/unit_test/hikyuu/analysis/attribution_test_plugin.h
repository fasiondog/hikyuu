/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-06
 *      Author: fasiondog
 */

#pragma once

#include <atomic>

#include <hikyuu/StockManager.h>
#include <hikyuu/plugin/device.h>
#include <hikyuu/plugin/interface/plugins.h>

namespace hku {

/** The recorder and the engine live in the plugin: a valid license is required. */
inline bool attributionPluginAvailable() {
    auto* plugin = StockManager::instance().getPlugin<AttributionPluginInterface>(
      HKU_PLUGIN_ATTRIBUTION, false);
    return plugin && isValidLicense();
}

/** Cases skipped for the missing plugin; silent per case like the extind ones, the runner prints
 * the count once so a green run cannot hide them. */
inline std::atomic<int> g_attributionSkipped{0};

}  // namespace hku

#define ATTRIBUTION_PLUGIN_GUARD()            \
    if (!hku::attributionPluginAvailable()) { \
        ++hku::g_attributionSkipped;          \
        return;                               \
    }
