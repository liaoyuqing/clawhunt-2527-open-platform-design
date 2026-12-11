# 会员空间平台开放平台 scope 清单（草案 v0.1）

本清单是 `open_app.scopes` 与 OAuth 授权页的唯一数据源；机器可读副本见
`scopes/scopes.json`，两处条目必须一致（`tests/test_docs_contract.py` 校验条数、
必填字段与读写分类）。

## 口径

- **数据范围**：默认按 `org_id` 收敛到应用所属会员企业；跨 org 读取一律不提供。
- **是否需会员授权**：`是` 表示除平台审核外，还需会员企业管理员在授权页显式确认
  （`authorization_code` 场景为会员用户本人在同意页确认）；`否` 仅限公开或本 app 自身数据。
- **最小授权**：应用申请时只能勾选清单内条目；审核按「业务必要」逐条裁剪，
  发布后新增 scope 必须重新走审核，不得静默扩权。
- **令牌绑定**：access_token 记录 `scopes` 快照；scope 被裁剪后旧令牌按新快照收窄，
  不因缓存继续放行。

## 清单（13 项）

| scope | 名称 | 读写 | 数据范围 | 需会员授权 |
| --- | --- | --- | --- | --- |
| `events:read` | 活动公开信息 | 读 | 活动 ID、标题、简介、起止时间、场地名称、报名状态；不含报名人名单、联系方式与任何费用字段 | 否 |
| `events:write` | 活动创建与发布 | 写 | 本 org 名下活动草稿、发布、取消、名额与报名配置；写入限于应用所属会员企业 | 是 |
| `bookings:read` | 空间预订记录 | 读 | 本 org 预订：预订 ID、空间 ID、起止时间、人数、状态；不含金额、支付状态、合同条款 | 是 |
| `bookings:write` | 空间预订写入 | 写 | 创建、改期、取消本 org 预订；不可跨 org，不可改他人预订 | 是 |
| `company_profile:read` | 企业公开档案 | 读 | 企业名、行业、规模区间、注册地城市、官网、简介；不含手机、邮箱、证件与股权 | 否 |
| `company_profile:write` | 企业档案维护 | 写 | 本 org 公开档案字段；不含认证状态、会员等级等平台侧字段 | 是 |
| `resources:read` | 资源对接目录 | 读 | 资源 ID、类型、名称、可对接时段、所属企业公开名；不含内部报价、联系人、历史成交 | 是 |
| `leads:read` | 商机线索读取 | 读 | 本 org 收到的线索：线索 ID、来源、需求摘要、状态；联系人「姓+称谓」，手机号掩码后 4 位 | 是 |
| `leads:write` | 商机线索提交 | 写 | 提交或更新本 org 商机与对接意向；不可读其他 org 线索，不可改派他人线索 | 是 |
| `members:read` | 成员基础信息 | 读 | 本 org 成员 ID、显示名、职位、部门；不含手机、邮箱、证件、薪酬与考勤 | 是 |
| `webhooks:manage` | Webhook 订阅管理 | 写 | 本 app 的订阅增删改、密钥轮换、投递日志；不可读其他 app 订阅 | 是 |
| `usage:read` | 配额与用量读取 | 读 | 本 app 调用量、配额余量、限流命中、错误率与延迟聚合；不含其他 app 数据 | 否 |
| `audit:read` | 调用审计读取 | 读 | 本 app 审计：请求 ID、方法、路径模板、状态码、耗时、来源 IP；不含请求体与令牌明文 | 是 |

## 明确不开放的接口与 scope

| 范围 | 处理 | 原因 |
| --- | --- | --- |
| 金额计算、计价、优惠、结算与支付 | 不设 scope，网关层直接 404 | 计价规则属平台核心资产，且涉及资金合规 |
| 会员个人敏感信息批量导出（证件号、手机号全量、银行账户） | 不设 scope | 个人信息保护与数据主权要求；单条脱敏读取也不在本期范围 |
| 合同、发票、账单明细 | 不设 scope | 含金额与商业条款 |
| 后台管理与审核接口（应用审批、会员封禁） | 仅平台内部控制台可用，不暴露给 open_app | 越权风险 |
| 全平台企业名录与全量活动导出 | 不设 scope | 防止数据爬取与二次贩卖 |

## scope 与接口分级映射

| 接口 | 方法 | 所需 scope | 限流分级 |
| --- | --- | --- | --- |
| `/open/v1/events` | GET | `events:read` | 读 60 次/分 |
| `/open/v1/events` | POST | `events:write` | 写 10 次/分 |
| `/open/v1/bookings` | GET | `bookings:read` | 读 60 次/分 |
| `/open/v1/bookings` | POST/PATCH | `bookings:write` | 写 10 次/分 |
| `/open/v1/company/profile` | GET | `company_profile:read` | 读 60 次/分 |
| `/open/v1/company/profile` | PATCH | `company_profile:write` | 写 10 次/分 |
| `/open/v1/resources` | GET | `resources:read` | 读 60 次/分 |
| `/open/v1/leads` | GET | `leads:read` | 读 60 次/分 |
| `/open/v1/leads` | POST | `leads:write` | 写 10 次/分 |
| `/open/v1/members` | GET | `members:read` | 读 60 次/分 |
| `/open/v1/webhooks` | POST/DELETE | `webhooks:manage` | 写 10 次/分 |
| `/open/v1/apps/{app_id}/usage` | GET | `usage:read` | 读 60 次/分 |
| `/open/v1/apps/{app_id}/audit` | GET | `audit:read` | 读 60 次/分 |
| `/oauth/token` | POST | 无（凭 client 凭证） | 鉴权 20 次/分 |
