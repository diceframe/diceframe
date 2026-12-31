# Community store interactions v1 · 第三方商店在线互动

Optional extension to the [static catalog](COMMUNITY_STORE_V1.md). [OpenAPI 3.1](STORE_INTERACTIONS_V1.openapi.yml) defines the shop-facing HTTP interface. See the [operator guide](https://github.com/diceframe/diceframe-content/blob/main/docs/en/community-store.md) and [reference service](../../scripts/serve_content_store.py).

本扩展由店方单独启用。[开店教程](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/community-store.md)介绍部署与设备配对。普通静态商店无需运行服务或修改目录。

## Discovery · 能力声明

Add this member to the root catalog object. The reference service adds it when serving the index.

```json
{
  "interactions": {
    "protocol": 1,
    "base_path": "api/v1/",
    "privacy_path": "privacy",
    "features": ["likes", "ratings", "favorites"]
  }
}
```

Both paths resolve beneath the catalog directory, on the same public HTTPS origin. API directory segments contain ASCII letters, digits, underscores or hyphens, with a trailing slash. The privacy document may have a filename extension. Use direct JSON responses with identity encoding, under 2 MiB, and no redirects. Private responses must use `Cache-Control: no-store`. Serve the operator's privacy and removal notice at the declared path.

目录声明与实际服务的共同能力决定客户端可用操作。未知版本、无效声明不会关闭静态目录。隐私说明与 API 均须和目录同源，禁用重定向。凭据与本地订阅、目录、接口及隐私说明地址绑定。改变地址前请让用户先处理旧身份。服务不可用时只显示目录中的统计和本机书签，用户可以关闭同步。

## Lifecycle · 交互流程

All paths below are relative to `base_path`. The DiceFrame backend contacts the operator directly. No Hub identity, browser cookies or install reports are forwarded.

| Request | Behavior |
| --- | --- |
| GET status | Public aggregates for active packs. An optional bearer token adds private likes and ratings. No bookmarks in this response. |
| POST session | After consent, send `{}` to create an identity or a one-use `pair_code` to link a device. Store the returned bearer token privately on the backend. |
| POST pair | A connected device can issue one code at a time, valid for ten minutes. The reference service allows 16 devices per identity. |
| PUT packages/{id}/like | Send a boolean `liked`. Repeating the same value leaves the total unchanged. |
| PUT packages/{id}/rating | Send integer `stars` from 1 to 5, or null to remove the rating. Each identity contributes at most one rating per package ID. |
| GET favorites | Fetch a private snapshot of up to 2,000 IDs and a monotonically increasing revision. Only request this after separate consent. |
| PUT favorites/{id} | Send boolean `favorite` and the observed `revision`. An already satisfied target is idempotent. A conflicting write returns HTTP 409 and the current snapshot. Refresh and let the user retry. |
| DELETE session | Revoke this device and its outstanding code. Disconnecting the last device can make the identity unreachable. |
| DELETE identity | After confirmation, erase the identity, interactions, codes and linked devices. Local installations and saves remain. |

示例为匿名浏览时的 `GET status` 响应。零人评分时均分为 null。下载量由店主在静态目录中另行提供。收藏记录为私有数据，不进入公共计数。

```json
{
  "protocol": 1,
  "features": ["likes", "ratings", "favorites"],
  "stats": {"pine-harbor": {"likes": 2, "rating_count": 0, "rating_average": null}},
  "personal": {}
}
```

每个实例的管理员共用本实例在本店的身份。首次创建或配对须明确同意。配对码与长期凭据都应视为隐私数据。收藏同步单独开启，不上传原有本机书签。在线收藏按店方快照展示，刷新时拉取，写入失败不自动覆盖。关闭同步后恢复原有本机书签。移除订阅仅忘记本机连接，清除店方数据应先调用删除身份接口。

Invalid payloads return 400, invalid credentials or pairing codes 401, withdrawn packages or unavailable features 404, conflicting writes or capacity limits 409 and rate limits 429. A failed request must never imply that remote data was deleted. Consent, origin isolation, pairing, conflicts, deletion and fallback are exercised in the [integration suite](../../tests/test_store_interactions.py).

## Deployment tools · 部署工具

Use the [DiceFrame Bazaar template](https://github.com/diceframe/diceframe-bazaar) to deploy an interactive store. The DiceFrame test suite exercises the [reference service](../../scripts/serve_content_store.py).

可用 [DiceFrame Bazaar 模板](https://github.com/diceframe/diceframe-bazaar)架设互动集市。DiceFrame 测试套件继续使用[参考服务](../../scripts/serve_content_store.py)。
