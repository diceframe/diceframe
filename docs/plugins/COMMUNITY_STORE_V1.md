# Community store catalog v1 · 第三方商店静态目录

This contract applies to clients with the Community stores entry. See the [setup guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/community-store.md) for publishing instructions. A static store can report aggregate statistics. It receives no votes, tokens, bookmarks or Hub events through this protocol.

适用于提供「第三方商店」入口的客户端。发布步骤见[开店指南](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/community-store.md)。静态商店提供汇总数字，本协议没有用户身份、点赞、评分或收藏同步写入接口。

Optional online extension · 可选在线扩展 [Store interactions v1](STORE_INTERACTIONS_V1.md)

## Example · 示例

The zero digest is a placeholder. Use the archive's SHA-256 before publishing. 示例摘要仅用于演示，发布前必须使用实际归档摘要。

```json
{
  "schema_version": 1,
  "name": "Pine Club",
  "entries": [
    {
      "id": "pine-harbor",
      "version": "1.0.1",
      "name": "A Letter from the Harbor",
      "description": "A coastal mystery.",
      "status": "active",
      "artifact": {
        "path": "packs/pine-harbor-1.0.1.dfplugin",
        "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
      },
      "stats": { "downloads_total": 92, "likes": 8, "rating_average": 4.5, "rating_count": 4 }
    }
  ]
}
```

## Wire format · 传输约束

- Public HTTPS origin on port 443. Provide an ASCII URL ending in `.json` without credentials, query or fragment. Serve both catalog and archives as direct HTTP 200 responses with identity encoding, without redirects. 公网 HTTPS 直连，标准端口，地址只用 ASCII，不带凭据、查询参数或片段。目录和包都须直接返回未压缩正文。
- UTF-8 JSON object, at most 2 MiB and 2,000 entries. Schema version must be the integer 1. Duplicate package IDs or invalid required fields reject the entire catalog. 每个包 ID 一条。重复 ID 或非法必填字段会导致整份目录被拒绝。
- Name and ID fields must be nonblank, at most 128 characters. Package IDs use lowercase letters and digits in hyphen-separated groups. Versions contain one to four decimal components, at most 48 characters. Optional descriptions allow 2,048 characters. 名称和 ID 不可为空。包 ID 用小写英文字母、数字和分隔用的短横线。版本为一至四段点分数字。
- `artifact.path` is relative to the catalog directory. Use directories made of ASCII letters, digits, underscores or hyphens. The filename may additionally contain dots after its first character and must end in `.dfplugin`. Never use absolute paths, percent escapes or parent paths. `artifact.sha256` is 64 lowercase hexadecimal digits over the exact file bytes. 包路径相对于目录文件，须同源，禁止绝对路径、转义和向上跳转。摘要以实际归档字节计算。
- `status` must be `active`, `paused` or `withdrawn`. Only active entries can install or update. Withdrawal never removes installed files. 仅上架状态允许安装和更新。撤回不会删除本地文件。
- Optional `stats` accepts nonnegative safe integers for `downloads_total`, `likes`, and `rating_count`. An average requires a positive count and a number from 1 through 5. Omit unknown values. Counts are operator reports, not comparable across stores. 未知指标留空。平均分须有正数评价人数。统计由店主提供，不能据此跨店排名。

## Installation · 安装与更新

Catalog fields cannot grant permissions. The installed manifest must match the selected ID and version and declare `plugin_type=content-pack` and `content_delivery_mode=catalog`. Static contributions only. The client checks file types, configuration, permissions, dependencies, save bindings and exact artifact bytes. Package compatibility follows the installed host. The catalog is fetched again before publication to catch withdrawals.

商店不能授予权限。安装时核对清单、包 ID、版本、交付模式和摘要，只接受静态贡献。客户端会复查条目状态、文件类型、配置、权限、依赖和存档占用。兼容性以实际安装端为准。

Each subscription has a local identifier. The host continues to allocate one installation per package ID. Updates require the original subscription and a higher version. A different store, a re-added subscription, a local import or changed bytes under the same version cannot acquire update authority through this catalog. The digest binds the file to the listing, without authenticating the store operator.

每次添加商店都会产生独立的本地订阅标识。全局每个包 ID 只能安装一份。更新需要原订阅和更高的版本号。换店、重加、本地导入和同版换包均不能借商店接管更新。文件摘要只校验目录与文件的一致性，无法证明作者身份。

Implementation and tests · 实现与测试

- [Catalog and package policy](../../src/plugin_host/store_catalog.py)
- [Store generator](../../scripts/build_content_store.py)
- [Service](../../src/webui/services/content_stores.py)
- [Integration tests](../../tests/test_content_stores.py)
