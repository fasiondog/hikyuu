/*
 *  Copyright (c) 2026 hikyuu.org
 *
 *  Created on: 2026-12-06
 *      Author: fasiondog
 */

#pragma once

#include <atomic>

#include <nlohmann/json.hpp>

#include <hikyuu/StockManager.h>
#include <hikyuu/plugin/device.h>
#include <hikyuu/plugin/interface/plugins.h>

namespace hku {

/** The recorder and the engine live in the plugin: only a plugin built against the current
 * interface can serve these cases. */
inline bool attributionPluginAvailable() {
    auto* plugin = StockManager::instance().getPlugin<AttributionPluginInterface>(
      HKU_PLUGIN_ATTRIBUTION, false);
    if (!plugin) {
        return false;
    }
    try {
        return nlohmann::json::parse(plugin->info()).value("interface_version", 0) ==
                 AttributionPluginInterface::INTERFACE_VERSION &&
               isValidLicense();
    } catch (...) {
        return false;
    }
}

/** Cases skipped for the missing plugin; the runner prints it so a green run cannot hide them. */
inline std::atomic<int> g_attributionSkipped{0};

}  // namespace hku

#define ATTRIBUTION_PLUGIN_GUARD()                                      \
    if (!hku::attributionPluginAvailable()) {                           \
        ++hku::g_attributionSkipped;                                    \
        MESSAGE("attribution plugin unavailable or outdated: skipped"); \
        return;                                                         \
    }
