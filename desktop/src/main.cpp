// xiaotu.online 静态站点的 Fenestra 桌面外壳。
// 站点文件由 fns embed 内嵌，运行时通过 app:// 直接加载，不做任何 URL/HTML 改写。
// --selftest 依次验证目录式 URL、CSP 外链白名单、404 回退与外链导航策略。
#include <chrono>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <thread>
#include <utility>

#include "fns/kernel/asset.h"
#include "fns/kernel/platform.h"
#include "fns/kernel/runtime.h"
#include "fns/kernel/url_policy.h"

namespace fns::gen {
std::unique_ptr<fns::kernel::AssetProvider> make_embedded_assets();
}

namespace {

// 各阶段共用一套页面内探测：路径解析、CSP、内联脚本、跨源请求与 404 回退。
constexpr std::string_view kDiagnosticsTemplate = R"JS(
(async function () {
  var report = {
    phase: __PHASE__,
    href: location.href,
    title: document.title,
    csp: (document.querySelector('meta[http-equiv="Content-Security-Policy"]') || {}).content || null
  };
  var violations = [];
  document.addEventListener('securitypolicyviolation', function (event) {
    violations.push(event.violatedDirective + ' blocked ' + event.blockedURI);
  });
  var images = Array.prototype.slice.call(document.images);
  report.jsClassApplied = document.documentElement.classList.contains('js');
  report.secureContext = window.isSecureContext;
  report.cssRuleCount = (document.styleSheets[0] && document.styleSheets[0].cssRules.length) || 0;
  report.imageCount = images.length;
  report.imagesLoaded = images.filter(function (img) {
    return img.complete && img.naturalWidth > 0;
  }).length;
  report.scripts = Array.prototype.slice.call(document.scripts).map(function (s) {
    return s.src || '(inline)';
  });
  report.navHrefs = Array.prototype.slice.call(document.querySelectorAll('#site-nav a'))
    .map(function (a) { return a.getAttribute('href'); });

  var probe = async function (url) {
    try {
      var response = await fetch(url, { cache: 'no-store' });
      return response.status + ' ' + (response.headers.get('content-type') || '');
    } catch (error) {
      return 'error: ' + error.message;
    }
  };
  report.fetch = {};
  var urls = [
    '/assets/css/site.css',
    'assets/css/site.css',
    '../assets/css/site.css',
    '/assets/js/site.js?v=20261201',
    '/assets/img/favicon.png?v=20261119b',
    '/',
    '/xiaotu/',
    '/xiaotu/index.html',
    '/download/#xiaotu'
  ];
  for (var i = 0; i < urls.length; ++i) {
    report.fetch[urls[i]] = await probe(urls[i]);
  }

  // 资源未命中应回退到站点 404.html（状态 404 + HTML 正文）。
  try {
    var missing = await fetch('/no-such-page', { cache: 'no-store' });
    report.notFoundStatus = missing.status;
    report.notFoundContentType = missing.headers.get('content-type');
    var body = await missing.text();
    report.notFoundUsesSitePage = body.indexOf('这个页面不存在') !== -1;
  } catch (error) {
    report.notFoundStatus = 'error: ' + error.message;
  }

  // 页面里的真实脚本都是外链；动态插一段内联脚本，验证 CSP 是否拦截。
  await new Promise(function (resolve) {
    var script = document.createElement('script');
    script.textContent = 'window.__inlineRan = true;';
    document.head.appendChild(script);
    setTimeout(resolve, 120);
  });
  report.inlineScriptExecuted = window.__inlineRan === true;

  // 站点脚本会从 dl.xiaotu.online 拉更新清单；验证 connect-src 白名单是否放行。
  var manifestUrl = 'https://dl.xiaotu.online/mote/updates/stable/manifest.json';
  try {
    var manifest = await fetch(manifestUrl, { mode: 'cors' });
    report.externalFetch = 'status ' + manifest.status;
  } catch (error) {
    report.externalFetch = 'error: ' + error.message;
  }
  // no-cors 只受 CSP 约束，不受对端 CORS 头影响；能拿到 opaque 说明请求已放行。
  try {
    var opaque = await fetch(manifestUrl, { mode: 'no-cors' });
    report.externalFetchNoCors = opaque.type;
  } catch (error) {
    report.externalFetchNoCors = 'error: ' + error.message;
  }

  await new Promise(function (resolve) { setTimeout(resolve, 1200); });
  report.manifestRows = Array.prototype.slice.call(document.querySelectorAll('[data-manifest]'))
    .map(function (node) { return node.getAttribute('data-synced') || 'pending'; });
  report.violations = violations;

  if (window.chrome && window.chrome.webview) {
    window.chrome.webview.postMessage(JSON.stringify(report));
  }
})();
)JS";

std::string diagnostics_for(int phase) {
    std::string script(kDiagnosticsTemplate);
    const std::string token = "__PHASE__";
    script.replace(script.find(token), token.size(), std::to_string(phase));
    return script;
}

// 在页面左上角注入一个 target="_blank" 外链探针；外部用真实鼠标点击它。
// 平台层只拦截“用户触发”的外链导航，脚本模拟的跳转不算。
constexpr std::string_view kClickProbeScript = R"JS(
(function () {
  var link = document.createElement('a');
  link.id = 'fns-ext-probe';
  link.textContent = 'EXTERNAL PROBE';
  link.href = 'https://example.com/';
  link.target = '_blank';
  link.style.cssText = 'position:fixed;left:20px;top:20px;width:260px;height:120px;' +
    'display:flex;align-items:center;justify-content:center;background:#fff;color:#c00;' +
    'border:3px solid #c00;z-index:2147483647;font:700 18px sans-serif;text-decoration:none';
  link.addEventListener('click', function () {
    window.chrome.webview.postMessage(JSON.stringify({ probe: 'clicked' }));
  });
  document.body.appendChild(link);
  var rect = link.getBoundingClientRect();
  window.chrome.webview.postMessage(JSON.stringify({
    probe: 'ready',
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
    width: rect.width,
    height: rect.height,
    dpr: window.devicePixelRatio || 1,
    href: location.href
  }));
})();
)JS";

constexpr std::string_view kFinalHrefScript =
    "window.chrome.webview.postMessage(JSON.stringify({ probe: 'final', "
    "href: location.href }));";

const char* bool_text(bool value) { return value ? "true" : "false"; }

}  // namespace

int main(int argc, char** argv) {
    const bool selftest = argc > 1 && std::string_view(argv[1]) == "--selftest";

    fns::kernel::RuntimeConfig config;
    config.window.title = "小兔在线 · Fenestra 桌面外壳";
    config.window.width = 1280;
    config.window.height = 800;
    config.asset_provider = fns::gen::make_embedded_assets();
    // 站点从 OSS 读取版本清单；只把这一个精确 origin 追加到 connect-src。
    config.allowed_connect_origins = {"https://dl.xiaotu.online"};
    config.start_url = "app://localhost/index.html";

#if defined(_WIN32)
    auto platform = fns::kernel::make_win32_platform();
#elif defined(__APPLE__)
    auto platform = fns::kernel::make_cocoa_platform();
#else
    auto platform = fns::kernel::make_x11_platform();
#endif

    fns::kernel::Runtime runtime(std::move(config), std::move(platform));
    if (!runtime.initialize()) {
        std::fprintf(stderr, "xiaotu-site: initialize failed\n");
        return 1;
    }

    if (!selftest) {
        const bool click_probe =
            argc > 1 && std::string_view(argv[1]) == "--click-probe";
        if (!click_probe) {
            return runtime.run();
        }

        // 等外部脚本用真实鼠标点击探针，再按页面最终 URL 判断是否被拦截。
        // target="_blank" 走 NewWindowRequested：主 WebView 不会二次导航，
        // 因此点击后主动读一次 location.href，确认仍停留在应用内页面。
        bool probe_ready = false;
        bool clicked = false;
        bool second_navigation = false;
        std::string final_href;
        runtime.webview()->on_navigation_completed([&](bool) {
            if (!probe_ready) {
                probe_ready = true;
                runtime.webview()->eval(kClickProbeScript);
                return;
            }
            second_navigation = true;
            runtime.webview()->eval(kFinalHrefScript);
        });
        runtime.webview()->on_message([&](std::string_view text) {
            const std::string message(text);
            if (message.find("\"probe\":\"ready\"") != std::string::npos) {
                std::ofstream probe("click-probe.json", std::ios::binary);
                probe << message;
                probe.close();
            } else if (message.find("\"probe\":\"clicked\"") != std::string::npos) {
                clicked = true;
                // 给平台层处理 NewWindowRequested 留出时间，再读取最终地址。
                std::thread([&runtime] {
                    std::this_thread::sleep_for(std::chrono::milliseconds(1500));
                    runtime.platform().post([&runtime] {
                        runtime.webview()->eval(kFinalHrefScript);
                    });
                    std::this_thread::sleep_for(std::chrono::seconds(3));
                    runtime.platform().post([&runtime] { runtime.quit(); });
                }).detach();
            } else if (message.find("\"probe\":\"final\"") != std::string::npos) {
                final_href = message;
                runtime.quit();
            }
        });
        std::thread([&runtime] {
            std::this_thread::sleep_for(std::chrono::seconds(30));
            runtime.platform().post([&runtime] { runtime.quit(); });
        }).detach();

        const int probe_code = runtime.run();
        const bool final_on_app = final_href.find("app://") != std::string::npos;
        const bool stayed_on_app = final_on_app;
        const bool conclusive = clicked && !final_href.empty();
        std::ofstream result("click-report.json", std::ios::binary);
        result << "{\"probeReady\":" << bool_text(probe_ready)
               << ",\"probeTarget\":\"_blank\""
               << ",\"clicked\":" << bool_text(clicked)
               << ",\"secondNavigation\":" << bool_text(second_navigation)
               << ",\"stayedOnApp\":" << bool_text(stayed_on_app)
               << ",\"conclusive\":" << bool_text(conclusive)
               << ",\"final\":" << (final_href.empty() ? "null" : final_href) << "}\n";
        result.close();
        std::printf("xiaotu-site: click-probe ready=%d clicked=%d second_nav=%d stayed_on_app=%d\n",
                    probe_ready ? 1 : 0, clicked ? 1 : 0, second_navigation ? 1 : 0,
                    stayed_on_app ? 1 : 0);
        return probe_code;
    }

    std::string output;
    int phase = 0;
    bool unexpected_failure = false;
    bool not_found_nav_failed = false;
    // 首页 → 目录式 URL → 下载页（外链清单）→ 不存在的路径（404 回退）。
    const std::string not_found_url = "app://localhost/no-such-page";
    const std::string targets[] = {"app://localhost/xiaotu/",
                                   "app://localhost/download/index.html", not_found_url};
    std::size_t next_target = 0;
    std::string current;
    auto advance = [&]() {
        if (next_target < std::size(targets)) {
            current = targets[next_target++];
            runtime.webview()->load_url(current);
        } else {
            runtime.quit();
        }
    };

    runtime.webview()->on_navigation_completed([&](bool ok) {
        if (!ok) {
            // 部分引擎会把 404 状态视为导航失败；404 页仍可渲染，继续采集。
            output += "{\"navFailed\":\"" + current + "\"}\n";
            if (current == not_found_url) {
                not_found_nav_failed = true;
            } else {
                unexpected_failure = true;
                advance();
                return;
            }
        }
        runtime.webview()->eval(diagnostics_for(phase));
    });
    runtime.webview()->on_message([&](std::string_view text) {
        output.append(text.data(), text.size());
        output.push_back('\n');
        ++phase;
        advance();
    });

    const int code = runtime.run();

    // 外链导航策略按 URL 分类（与平台层 NavigationStarting 使用同一判定）。
    struct PolicyCase {
        const char* url;
    };
    const PolicyCase cases[] = {
        {"https://gitee.com/lin-yuwei168/site"},
        {"https://dl.xiaotu.online/xiaotu/manual.pdf"},
        {"https://beian.miit.gov.cn/"},
        {"mailto:458499311@qq.com"},
        {"app://localhost/index.html"},
        {"http://127.0.0.1:5173/"},
        {"about:blank"},
    };
    output += "{\"urlPolicy\":{";
    bool first = true;
    for (const PolicyCase& item : cases) {
        const bool external = fns::kernel::should_open_in_system_browser(item.url);
        if (!first) {
            output.push_back(',');
        }
        first = false;
        output += "\"" + std::string(item.url) + "\":" + bool_text(external);
    }
    output += "}}\n";

    std::ofstream report("selftest-report.json", std::ios::binary);
    report << output;
    report.close();
    std::printf("xiaotu-site: selftest phases=%d unexpected_failure=%d not_found_nav_failed=%d "
                "report_bytes=%zu\n",
                phase, unexpected_failure ? 1 : 0, not_found_nav_failed ? 1 : 0, output.size());
    return (code == 0 && phase >= 4 && !unexpected_failure) ? 0 : 2;
}
