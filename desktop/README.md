# xiaotu.online 的 Fenestra 桌面外壳

把本仓库的真实静态站点原样嵌入 Fenestra，验证 `app://` 资源协议、CSP 与打包体积。
站点源文件未做任何修改，所有适配都在外壳层。

## 构建与运行

```powershell
$env:FENESTRA_ROOT = "D:\projects\fenestra"
cmake -S desktop -B desktop/build -G "Visual Studio 17 2022" -A x64
cmake --build desktop/build --config Release --target xiaotu_site

desktop\build\Release\xiaotu-site.exe            # 正常打开窗口
desktop\build\Release\xiaotu-site.exe --selftest # 自动采集并写出 selftest-report.json
```

> 验证时 `D:\projects\fenestra` 工作区存在未提交的 CLI 重构，`fns_cli` 因缺少新源文件链接失败。
> 本次改用 `git archive HEAD`（b09ee78）的干净快照构建，不改动该仓库；结论与工作区代码无关。
> 等该仓库改动提交后，把 `FENESTRA_ROOT` 指回 `D:\projects\fenestra` 即可。

构建期由 `fns embed` 把暂存后的站点文件生成 `assets.gen.cpp`，运行时通过
`config.asset_provider = make_embedded_assets()` 从内存加载，不随包附带资源目录。

## 外壳层的两处适配

1. **目录 URL 回退**：`/xiaotu/` 经 `asset_path_from_url` 归一化为 `xiaotu`，目录资源提供者
   只认具体文件，回退到 `xiaotu/index.html`。
2. **HTML 站内链接改写**：加载 HTML 时把 `href="/xiaotu/"`、`href="/download/#xiaotu"`
   改成 `href="/xiaotu/index.html"`、`href="/download/index.html#xiaotu"`。
   原因见问题 1：目录路径返回的 `Content-Type` 是 `application/octet-stream`，导航会失败。

回退页还会自行补一份与 `kDefaultCsp` 相同的 CSP，原因见问题 2。

## app:// 路径行为实测

在首页与 `/xiaotu/index.html` 上分别 `fetch` 探测（均为 `app://localhost` 源）：

| 请求 | 结果 |
| --- | --- |
| `/` | 200，`asset_path_from_url` 把空路径特判为 `index.html` |
| `/index.html`、`/assets/css/site.css` | 200 |
| `assets/css/site.css`（首页） | 200 |
| `assets/css/site.css`（子页） | 404，按 URL 所在目录解析成 `/xiaotu/assets/...` |
| `../assets/css/site.css` | 200 |
| `?v=20261201`、`#xiaotu` | 查询串/片段被剥离，200 |
| `/xiaotu/` | fetch 200，但 `Content-Type: application/octet-stream` |
| `/xiaotu/index.html` | 200，`text/html` |
| 导航到 `/xiaotu/` | 失败（`NavigationCompleted.IsSuccess=false`） |
| 导航到 `/xiaotu/index.html`、`/` | 成功 |

站点本身全部使用根绝对路径，所以子页的相对路径 404 不影响真实页面，只说明相对路径按
当前文档目录解析。

## CSP 实测

- 框架给每个 HTML 注入默认策略：`default-src 'self'; script-src 'self'; ...; connect-src 'self'`。
- 站点唯一脚本 `assets/js/site.js` 是外链 self 资源，正常执行：`html.js` 类生效、171 条 CSS
  规则可读、首页 3 张图片全部加载。
- **内联脚本**：站点没有内联 `<script>`，也没有 `onclick=` 之类内联事件属性，所以实际没有
  内容被挡。动态插入的内联脚本会被 `script-src-elem` 拦截（selftest 的 `violations` 有记录），
  说明策略确实生效；站点以后若加内联脚本会与浏览器表现不一致。
- **跨源请求**：`connect-src 'self'` 拦截了 `site.js` 对
  `https://dl.xiaotu.online/*/updates/stable/manifest.json` 的 fetch。下载页 4 个
  `[data-manifest]` 行全部落到 `data-synced="fallback"`，版本、体积、SHA256 保持页面写死的值，
  页面不报错（脚本本身是静默降级设计）。
- `app://` 被注册为安全上下文：`isSecureContext=true`、`navigator.clipboard` 可用，
  页脚复制按钮走安全上下文分支。

## 问题与现象

1. **目录式 URL 无法作为导航目标（影响最大）**
   - `asset_path_from_url("app://localhost/xiaotu/")` 得到 `xiaotu`，资源层没有目录索引概念。
   - 即使外壳补了 `index.html` 回退，`webview2_asset.cpp` 仍按“请求路径”取 MIME：
     `mime_type_for("xiaotu")` → `application/octet-stream`，WebView2 不把它当文档导航。
   - 现象很隐蔽：`fetch('/xiaotu/')` 返回 200，只有真实导航才失败。
   - 站点所有内页链接都是 `/xxx/` 形式，框架不改的话整个站点点不进内页。
   - 建议框架支持目录 → `index.html` 映射，并按最终文件扩展名给出 `Content-Type`；
     或提供导航拦截/URL 重写钩子。
2. **CSP 注入按请求路径扩展名判断**：虚拟路由（无 `.html`）即使返回 HTML 也不会注入
   CSP。外壳回退页需要自己补，容易出现“某些页面没有 CSP”的不一致。
3. **默认 CSP 与站点自身依赖冲突**：`connect-src 'self'` 封掉了 OSS 更新清单请求，
   下载页版本信息静默回退到内置值。打包真实站点时需要按站点需求放宽 `connect-src`
   （如果以后引外链图片/字体，还要考虑 `img-src`/`font-src`）。
4. **外部链接没有导航策略**：框架未暴露 `NavigationStarting` / `NewWindowRequested`，
   站点里的 Gitee、下载子域、备案链接会在同一个 WebView 里导航离开 `app://`，
   `target="_blank"` 的行为只能依赖 WebView2 默认。桌面壳需要“外链走系统浏览器”的策略。
5. **站点 404.html 不生效**：资源未命中时框架返回纯文本 `asset not found`，
   不会使用站点自己的 404 页面。
6. **懒加载图片**：`/xiaotu/` 首屏只加载图标，`loading="lazy"` 的产品截图在滚动前
   `naturalWidth=0`，属于正常浏览器行为，不是资源失败。

## 打包体积

| 项目 | 体积 |
| --- | --- |
| 参与打包的站点文件 | 21 个 / 623,716 字节 |
| 站点仓库原始文件 | 705,118 字节（含 LICENSE、README、tools/render_site.py，未打包） |
| 生成 `assets.gen.cpp` | 3,319,052 字节（十六进制字面量，仅构建期存在） |
| `xiaotu-site.exe` | 903,168 字节（资源约占 69%） |
| `WebView2Loader.dll` | 195,424 字节 |
| 发行目录合计 | 1,098,592 字节（1.05 MiB） |
| 发行 ZIP | 600,939 字节 |

本机没有 zstd，`fns embed` 输出 `0 zstd / 21 raw`，资源全部原样存储；图片本身已压缩，
文本类（HTML/CSS/JS）在 ZIP 里还能再压一部分。框架找到 zstd 时会自动压缩，体积会更小。

## 自检输出

`--selftest` 会依次加载首页、`/xiaotu/index.html`、`/`，并尝试一次目录 URL 导航，
把页面内采集的 JSON 写入运行目录下的 `selftest-report.json`，包括 fetch 状态、
`Content-Type`、CSP 违规、内联脚本是否执行、图片加载情况与改写后的导航链接。
