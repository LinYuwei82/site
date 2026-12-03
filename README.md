# site · 小兔在线官网

`https://xiaotu.online` 的静态站点源码。站点为三款自研桌面软件提供介绍、下载入口与手册索引：

- **小兔进销存**：面向小微门店的轻量进销存（macOS / Windows）
- **DevCard**：物业设备台账与设备管理卡打印工具（macOS / Windows）
- **Mote**：原生薄外壳 + 系统 WebView 的 Markdown 查看 / 编辑器（AGPL-3.0）

站点是纯静态页面：手写 HTML、一份 `assets/css/site.css`、一份原生 JS（`assets/js/site.js`），不开框架、不做构建、不加载第三方脚本或字体。

本仓库**只放页面、图片与一个纯标准库渲染脚本**（`tools/render_site.py`）。安装包、用户手册与更新清单一律由下载子域 `dl.xiaotu.online`（阿里云 OSS）提供，部署脚本在产品仓库里。

## 目录结构

```
site/
├── index.html            首页：三款产品概览
├── xiaotu/index.html     小兔进销存产品页
├── devcard/index.html    DevCard 产品页
├── mote/index.html       Mote 产品页
├── download/index.html   下载页：按更新清单渲染版本、体积、SHA256 与下载地址
├── docs/index.html       用户手册索引（PDF 链接 + 适用版本）
├── about/index.html      关于本站
├── privacy/index.html    隐私说明
├── 404.html              404 页（OSS 的 ErrorDocument 也指向它）
├── assets/
│   ├── css/site.css      全站样式（含深色模式）
│   ├── js/site.js        导航、复制、清单校准、公安备案占位
│   └── img/
│       ├── favicon.png / apple-touch-icon.png
│       ├── icons/        三款产品图标（mote / devcard / xiaotu）
│       └── shots/        产品截图
├── robots.txt
├── sitemap.xml
└── LICENSE               AGPL-3.0（与 Mote 仓库一致）
```

每个页面目录下只有一个 `index.html`，对外 URL 统一以 `/` 结尾（`/download/`、`/mote/` …）。

## 本地预览

页面里引用的是站点绝对路径（`/assets/...`），所以不能直接双击 `index.html`，要在仓库根目录起一个静态服务器：

```bash
cd site
python3 -m http.server 8000
# 浏览器打开 http://localhost:8000/
```

预览时注意：下载页的版本、体积、SHA256 和下载地址分两层——

1. **静态兜底值**：直接写在 HTML 里；
2. **运行时校准**：`site.js` 请求 `https://dl.xiaotu.online/<product>/updates/stable/manifest.json`，成功就用清单值覆盖，失败（离线、清单未发布、CORS）则保留兜底值。

因此本地看到的多半是兜底值，属正常现象；页面上的 `data-synced="fallback"` 也是这个含义。想确认兜底值与线上清单是否一致，用下面「维护约定」里的 `python3 tools/render_site.py --check`。

## 部署

部署脚本**不在本仓库**，在 mote 仓库的 `tools/release/` 下，通过 `SITE_DIR` 读取站点源码，默认值是 `../site`，即两个仓库检出在同一父目录：

```
workspace/
├── mote/
└── site/
```

### 正式站（ECS / nginx）

```bash
cd ../mote
bash tools/release/deploy_site.sh
# 站点不在默认位置时：
SITE_DIR=/path/to/site bash tools/release/deploy_site.sh
```

脚本流程：

1. 检查必需文件（首页、下载页、404、样式、脚本、favicon、sitemap、robots）；
2. 死链门禁：页面里所有 `https://dl.xiaotu.online/...` 链接必须返回 200，否则中止（`SKIP_LINK_CHECK=1` 可强制跳过，不推荐）；
3. SSH 预检后 `rsync -az --delete` 同步到 `deploy@47.107.36.33:/var/www/xiaotu`，远端目录与发布文件一致（`.git`、`tools/`、`README.md`、`LICENSE`、`.DS_Store` 等开发文件被排除）；
4. 校验远端入口页、下载页与静态资源是否都在；
5. 末尾自动调用 `tools/release/publish_site_oss.sh`，把同一份源码同步到 OSS 预览站（`pre.xiaotu.online`）。

可用 `DEPLOY_HOST`、`DEPLOY_PATH`、`DEPLOY_PORT` 覆盖地址。nginx 站点配置见 mote 仓库 `packaging/nginx-xiaotu.conf`。

### 预览镜像（OSS）

```bash
cd ../mote
bash tools/release/publish_site_oss.sh
# SITE_BUCKET=xiaotu-site-sz（默认）
```

`deploy_site.sh` 末尾会自动执行这一步，只有需要单独刷新预览站时才手动跑。

整站上传到深圳的 OSS 桶 `xiaotu-site-sz`，并删除桶里多余对象。脚本会自动：

- 把桶设为公共读并关闭「阻止公共访问」；
- 写入 `SupportSubDir=true` 的静态网站配置（否则 `/download/` 这类子目录会回落到首页），404 指向 `404.html`；
- 按扩展名设置 `Content-Type` 与缓存头（HTML `no-cache`，`assets/` 一周）；
- 对 `/`、`/xiaotu/`、`/devcard/`、`/mote/`、`/download/`、`/docs/`、`/about/`、`/privacy/` 与一个不存在的路径做线上校验。

依赖 `python3` + `oss2`（推荐专用虚拟环境 `~/.venvs/xiaotu-oss`），凭据共用 `~/.config/xiaotu-updates/.env`。OSS 默认域名 `*.aliyuncs.com` 对 HTML 强制下载，只适合 curl 校验；给人看请绑定自定义域名（如 `pre.xiaotu.online`）。预览域名证书由 mote 仓库的 `packaging/renew_site_cert.sh` 续期。

> 两个域名分工：`xiaotu.online` 放页面（本仓库），`dl.xiaotu.online` 放安装包、手册与更新清单，页面里的下载链接直接指向后者。

## 维护约定

### 下载页的版本信息从哪来

下载页每一行下载项都是一个 `data-manifest` 锚点，行内用 `data-field` 标出可被覆盖的字段：

```html
<div class="dl-row" data-manifest="mote-win-setup">
  <span class="mono" data-field="version">v1.0.40</span>
  <span data-field="size">3,564,712</span>
  <span data-field="size-human">约 3.4 MB</span>
  <code data-field="sha">54eb50b5…</code>
  <a data-field="href" href="https://dl.xiaotu.online/mote/mote-1.0.40-win64-setup.exe">下载 .exe</a>
</div>
```

锚点到「产品 / 平台 / 产物」的映射写在 `assets/js/site.js` 的 `SOURCES` 里，与 mote 仓库 `tools/render_download.py` 的 `SOURCES` 保持一致：

| 锚点 | 清单（`dl.xiaotu.online`） | platform | artifact |
| --- | --- | --- | --- |
| `xiaotu-mac` / `xiaotu-win-setup` / `xiaotu-win-zip` | `/xiaotu/updates/stable/manifest.json` | `macos` / `windows` / `windows` | `dmg` / `setup` / `portable` |
| `devcard-mac` / `devcard-win-setup` / `devcard-win-zip` | `/devcard/updates/stable/manifest.json` | 同上 | 同上 |
| `mote-mac` / `mote-win-setup` / `mote-win-zip` | `/mote/updates/stable/manifest.json` | 同上 | 同上 |

清单是 Schema v2，三款产品共用同一结构（完整定义见 mote 仓库 `docs/更新清单Schema-v2.md`）：

```json
{
  "manifest_version": 2,
  "platforms": {
    "macos": {
      "version": "1.0.40",
      "artifacts": {
        "dmg": {
          "url": "https://dl.xiaotu.online/mote/mote-1.0.40-macos-arm64.dmg",
          "size": 3219950,
          "sha256": "cfb0d95d…"
        }
      }
    },
    "windows": {
      "version": "1.0.40",
      "artifacts": {
        "setup": { "url": "…", "size": 3564712, "sha256": "54eb50b5…" },
        "portable": { "url": "…", "size": 1881457, "sha256": "de55ad72…" }
      }
    }
  }
}
```

页面字段与清单的对应关系：

| 页面字段 | 来源 | 备注 |
| --- | --- | --- |
| `data-field="version"` | `platforms.<os>.version` | 渲染时加 `v` 前缀 |
| `data-field="size"` | `artifacts.<key>.size` | 千分位分隔 |
| `data-field="size-human"` | 同上 | 换算成 `KB` / `MB` |
| `data-field="sha"` | `artifacts.<key>.sha256` | 同时写进 `title` 属性 |
| `data-field="href"` | `artifacts.<key>.url` | 直接作为下载链接 |

清单取不到时页面不报错，但显示的是 HTML 里的手抄值——所以**发版后必须把兜底值同步到最新**，否则离线或清单异常时会把旧版本号展示给用户。

### 站点渲染与门禁

站点仓库自带纯标准库脚本，不依赖 mote 仓库：

```bash
python3 tools/render_site.py          # 写回下载行与文档页当前版本
python3 tools/render_site.py --check  # 渲染一致性 / 站内链接 / 无 JS 冒烟 / 对比度
```

`--check` 读取线上三份 manifest，任何一项不通过都会退出 1；部署预检会先跑这一步。

### 发版后的同步流程

1. 产品已发布，`dl.xiaotu.online` 上的 `manifest.json` 已更新；
2. 在本仓库直接渲染页面：

   ```bash
   cd site
   python3 tools/render_site.py --check   # 只比对，有差异退出 1
   python3 tools/render_site.py           # 写回下载行与文档页当前版本
   ```

   （mote 仓库的 `tools/render_download.py` 是等价的旧入口，仍可用 `MOTE_SITE_DIR` 指向本站；部署预检实际调用的是本站 `tools/render_site.py`。）

3. 检查 `git diff`，确认只动了版本、体积、SHA256、下载地址；
4. 提交本仓库，再按「部署」一节发布。

`tools/render_site.py --check` 适合放在发布前门禁里：任何一项与线上清单不一致都会失败，避免再出现手抄值漂移。

### 其它约定

- **缓存失效**：`assets/` 的 CSS、JS、图标在各页 `<link>` / `<script>` / `<img>` 上带 `?v=YYYYMMDDx` 查询串；改资源后同步更新所有页面里的版本串，避免用户拿到旧缓存。
- **手册页**：`/docs/` 里的「适用版本」是手写文案，不读清单，产品手册更新后手动改。
- **备案信息**：页脚 ICP 备案号写在 HTML 里；公安备案号由 `site.js` 顶部的 `MPS_BEIAN` 控制，留空时整块不渲染，拿到编号后填入并发布即可。
- **页面对外契约**：所有下载链接必须指向 `dl.xiaotu.online`，发布脚本会逐个请求校验；不要引入 `localhost` 链接（OSS 发布脚本会直接拒绝）。
- **双远端**：`origin` 配了两个 pushurl（Gitee 与 GitHub），`git push origin main` 会同时推送两端；另有独立的 `github` 远程用于单独拉取。

## 许可证

本站点源码以 **GNU Affero General Public License v3.0（AGPL-3.0）** 发布，与 Mote 仓库保持一致，完整条文见 [LICENSE](LICENSE)。

Copyright (C) 2026 小兔在线

页面中出现的产品名称、图标与截图用于介绍对应产品，相关权利归各自权利人所有；安装包与用户手册的授权以产品自身的发布说明为准。
