// xiaotu.online 静态站点的 Fenestra 桌面外壳。
// 目标：不做站点改造，直接把仓库里的真实页面通过 app:// 嵌入并加载。
// --selftest 用页面内脚本采集 app:// 路径与 CSP 行为，结果写入 selftest-report.json。
#include <cstdio>
#include <fstream>
#include <iterator>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <utility>

#include "fns/kernel/asset.h"
#include "fns/kernel/csp.h"
#include "fns/kernel/platform.h"
#include "fns/kernel/runtime.h"

namespace fns::gen {
std::unique_ptr<fns::kernel::AssetProvider> make_embedded_assets();
}

namespace {

using fns::kernel::AssetProvider;

bool ends_with_html(std::string_view path) {
    return path.size() >= 5 && path.substr(path.size() - 5) == ".html";
}

// 站点的站内链接统一写成目录形式（/xiaotu/、/download/#xiaotu）。
// app:// 的响应头 Content-Type 由“请求路径”决定，目录路径没有扩展名，
// 会被当成 application/octet-stream，WebView2 因而不把它当文档导航。
// 因此加载 HTML 时把站内目录链接改写为显式的 index.html。
std::string rewrite_directory_links(std::string html) {
    const std::string_view href = "href=\"";
    std::size_t pos = 0;
    while ((pos = html.find(href, pos)) != std::string::npos) {
        const std::size_t begin = pos + href.size();
        const std::size_t end = html.find('"', begin);
        if (end == std::string::npos) {
            break;
        }
        const std::string value = html.substr(begin, end - begin);
        if (value.size() > 1 && value.front() == '/' && value[1] != '/') {
            const std::size_t cut = value.find_first_of("?#");
            const std::string path = value.substr(0, cut);
            if (path.size() > 1 && path.back() == '/') {
                const std::string suffix = cut == std::string::npos ? "" : value.substr(cut);
                html.replace(begin, end - begin, path + "index.html" + suffix);
                pos = begin + path.size() + std::string("index.html").size() + suffix.size() + 1;
                continue;
            }
        }
        pos = end + 1;
    }
    return html;
}

// 目录资源提供者只认具体文件，因此这里补一层 index.html 回退；
// 框架只按路径扩展名决定是否注入 CSP，虚拟目录路径不会命中 .html，
// 回退页在返回前自行补上与默认策略一致的 CSP。
class DirectoryIndexProvider final : public AssetProvider {
   public:
    explicit DirectoryIndexProvider(std::unique_ptr<AssetProvider> inner)
        : inner_(std::move(inner)) {}

    std::optional<std::string> load(std::string_view path) const override {
        if (auto direct = inner_->load(path)) {
            if (ends_with_html(path)) {
                return rewrite_directory_links(std::move(*direct));
            }
            return direct;
        }

        const std::size_t slash = path.rfind('/');
        const std::string_view last =
            slash == std::string_view::npos ? path : path.substr(slash + 1);
        if (last.find('.') != std::string_view::npos) {
            return std::nullopt;
        }

        std::string candidate(path);
        if (!candidate.empty()) {
            candidate.push_back('/');
        }
        candidate += "index.html";
        auto content = inner_->load(candidate);
        if (!content) {
            return std::nullopt;
        }
        return fns::kernel::inject_csp_meta(rewrite_directory_links(std::move(*content)),
                                            fns::kernel::kDefaultCsp);
    }

   private:
    std::unique_ptr<AssetProvider> inner_;
};

// 两阶段自检：先首页，再走一次目录式导航 /xiaotu/。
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
  report.clipboardApi = !!(navigator.clipboard && navigator.clipboard.writeText);
  report.cssRuleCount = (document.styleSheets[0] && document.styleSheets[0].cssRules.length) || 0;
  report.imageCount = images.length;
  report.imagesLoaded = images.filter(function (img) {
    return img.complete && img.naturalWidth > 0;
  }).length;
  report.imagesFailed = images.filter(function (img) {
    return !(img.complete && img.naturalWidth > 0);
  }).map(function (img) { return img.getAttribute('src'); });
  report.scripts = Array.prototype.slice.call(document.scripts).map(function (s) {
    return s.src || '(inline)';
  });
  report.navHrefs = Array.prototype.slice.call(document.querySelectorAll('#site-nav a'))
    .map(function (a) { return a.getAttribute('href'); });

  var probe = async function (url) {
    try {
      var response = await fetch(url, { cache: 'no-store' });
      return response.status;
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
  try {
    var directoryResponse = await fetch('/xiaotu/', { cache: 'no-store' });
    report.directoryContentType = directoryResponse.headers.get('content-type');
  } catch (error) {
    report.directoryContentType = 'error: ' + error.message;
  }

  // 页面里的真实脚本都是外链；这里动态插一段内联脚本，验证 CSP 是否拦截。
  await new Promise(function (resolve) {
    var script = document.createElement('script');
    script.textContent = 'window.__inlineRan = true;';
    document.head.appendChild(script);
    setTimeout(resolve, 120);
  });
  report.inlineScriptExecuted = window.__inlineRan === true;

  // 站点脚本会从 dl.xiaotu.online 拉更新清单；验证跨源 fetch 是否被 CSP 拦截。
  try {
    var manifest = await fetch('https://dl.xiaotu.online/mote/updates/stable/manifest.json',
                               { mode: 'cors' });
    report.externalFetch = 'status ' + manifest.status;
  } catch (error) {
    report.externalFetch = 'error: ' + error.message;
  }

  await new Promise(function (resolve) { setTimeout(resolve, 600); });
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

}  // namespace

int main(int argc, char** argv) {
    const bool selftest = argc > 1 && std::string_view(argv[1]) == "--selftest";

    fns::kernel::RuntimeConfig config;
    config.window.title = "小兔在线 · Fenestra 桌面外壳";
    config.window.width = 1280;
    config.window.height = 800;
    config.asset_provider =
        std::make_shared<DirectoryIndexProvider>(fns::gen::make_embedded_assets());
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
        return runtime.run();
    }

    std::string output;
    int phase = 0;
    bool unexpected_failure = false;
    bool directory_nav_failed = false;
    // 依次验证改写后的显式文件、站点根路径与原始目录式 URL；最后一个预期被挡住。
    const std::string directory_url = "app://localhost/xiaotu/";
    const std::string targets[] = {"app://localhost/xiaotu/index.html", "app://localhost/",
                                   directory_url};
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
            const bool expected = current == directory_url;
            if (expected) {
                directory_nav_failed = true;
            } else {
                unexpected_failure = true;
            }
            output += "{\"navFailed\":\"" + current +
                      "\",\"expected\":" + (expected ? "true" : "false") + "}\n";
            advance();
            return;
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

    std::ofstream report("selftest-report.json", std::ios::binary);
    report << output;
    report.close();
    std::printf("xiaotu-site: selftest phases=%d directory_nav_failed=%d unexpected_failure=%d "
                "report_bytes=%zu\n",
                phase, directory_nav_failed ? 1 : 0, unexpected_failure ? 1 : 0, output.size());
    return (code == 0 && phase >= 3 && !unexpected_failure) ? 0 : 2;
}
