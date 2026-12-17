# 会员空间平台开放平台设计草案

版本 v0.1（2026-12-11）· 对应工单 S6-PLAN-018 · 模块：二期规划与新会所复制

读者：平台核心团队、客户 IT、二期评审组。配套文件：`scopes/scope-list.md`（scope 清单）、
`docs/gateway-comparison.md`（网关对比）、`webhook/sign_verify.py`（签名验签实现）、
`webhook/delivery_policy.py`（重试与去重口径）。

## 0. 范围与边界

目标：让会员企业或已备案合作方在授权范围内调用会员空间平台的部分能力，形成可审核、
可计量、可追责的开放接口层。

本期交付的是设计草案与可运行的签名验签参考实现，不是完整网关实现；与 S2-IAM 的对接点
先用接口桩固定，等 IAM 工单交付后替换实现，不改调用方契约。

**明确不开放**：涉及金额计算、计价、优惠、结算与支付的接口；会员个人敏感信息
（证件号、全量手机号、银行账户）的读取与批量导出；合同、发票与账单明细；后台审核
与管理接口。清单见 `scopes/scope-list.md` 的「明确不开放的接口与 scope」。

与 IAM 的接口桩（本草案按此假设，实现时替换为 IAM 的真实客户端）：

```python
class IamAdapter(Protocol):
    def resolve_org(self, user_id: UUID) -> UUID: ...
    def has_data_scope(self, user_id: UUID, org_id: UUID, scope: str) -> bool: ...
    def is_org_admin(self, user_id: UUID, org_id: UUID) -> bool: ...
```

## 1. 应用模型 open_app

### 1.1 表结构

沿用平台统一字段（`id`、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、
`deleted_at` 软删除），新增开放平台字段如下（PostgreSQL 16）：

```sql
CREATE TYPE open_app_status AS ENUM ('pending_review','active','suspended','revoked');

CREATE TABLE open_app (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id                text NOT NULL UNIQUE,          -- 对外公开标识：app_ + 22 位 base32
    name                  text NOT NULL,                 -- 应用名称，会员企业内唯一
    org_id                uuid NOT NULL,                 -- 所属会员企业
    site_id               uuid,                          -- 可空：仅服务单一会所时填写
    owner_user_id         uuid NOT NULL,                 -- 企业侧负责人
    purpose               text NOT NULL,                 -- 用途说明，审核依据
    callback_url          text NOT NULL,                 -- 仅 https，禁止 userinfo 与片段
    status                open_app_status NOT NULL DEFAULT 'pending_review',
    scopes                text[] NOT NULL DEFAULT '{}',  -- 只能是 scope 清单中的条目
    ip_allowlist          cidr[] NOT NULL DEFAULT '{}',  -- 空数组表示不限制来源网段
    client_secret_hash    bytea NOT NULL,                -- sha256(client_secret)，明文不落库
    webhook_secret_enc    bytea NOT NULL,                -- KMS 信封加密，验签时需还原
    webhook_secret_prev_enc bytea,                       -- 轮换期内的上一把密钥
    secret_rotated_at     timestamptz,
    reviewed_by           uuid,
    reviewed_at           timestamptz,
    review_note           text,
    suspended_reason      text,
    revoked_at            timestamptz,
    created_at            timestamptz NOT NULL DEFAULT now(),
    created_by            uuid NOT NULL,
    updated_at            timestamptz NOT NULL DEFAULT now(),
    deleted_at            timestamptz
);

CREATE UNIQUE INDEX uq_open_app_org_name ON open_app (org_id, lower(name))
    WHERE deleted_at IS NULL;
CREATE INDEX ix_open_app_status ON open_app (status) WHERE deleted_at IS NULL;

ALTER TABLE open_app ADD CONSTRAINT ck_open_app_callback
    CHECK (callback_url LIKE 'https://%');
ALTER TABLE open_app ADD CONSTRAINT ck_open_app_scope_size
    CHECK (cardinality(scopes) <= 13);
```

`app_id` 一经签发不复用（含已吊销应用），防止旧凭证与日志指向被新应用误用。
`client_secret` 与 `webhook_secret` 是两把独立密钥：前者用于换取令牌，后者只用于
Webhook 签名，任一泄漏不牵连另一条链路。

### 1.2 状态机

| 当前状态 | 事件 | 下一状态 | 副作用 |
| --- | --- | --- | --- |
| （无） | 企业管理员提交申请 | pending_review | 生成 app_id，不签发任何凭证 |
| pending_review | 审核通过 | active | 签发 client_secret（仅展示一次），开通 scope |
| pending_review | 审核驳回 | pending_review | 写 review_note，企业可修改后重提 |
| active | 安全事件/滥用/欠费/会员到期 | suspended | 立即吊销全部 access/refresh 令牌，暂停 Webhook 投递 |
| suspended | 整改完成并复审通过 | active | 重新签发令牌；历史令牌不恢复 |
| active / suspended | 严重违规或企业注销 | revoked | 永久失效，保留 180 天审计数据 |
| revoked | 任何事件 | revoked | 终态，不可恢复；重新合作需新建应用 |

状态变更只允许平台审核员通过内部接口执行，且必须写审计；企业侧只能提交申请与查看
自己应用的状态。

### 1.3 审核流程

1. 会员企业管理员在控制台创建应用：名称、用途、回调地址、申请 scope、IP 白名单。
2. 平台在 3 个工作日内审核，检查项：企业资质有效、用途与 scope 匹配、回调地址为
   客户可控的 HTTPS 域名、scope 按最小必要裁剪、IP 白名单非空时格式合法。
3. 通过后签发 `app_id` 与 `client_secret`，页面只展示一次，库中仅存哈希。
4. scope 扩充、回调地址变更走变更单重新审核；审核期间旧配置继续生效，避免业务中断。
5. 审核记录保留 `reviewed_by`、`reviewed_at`、`review_note`，作为追责依据。

### 1.4 暂停与吊销

- 暂停（suspended）为可逆措施，用于安全事件、限流长期超限、会员欠费；进入暂停后
  令牌立即失效，Webhook 停止投递，恢复时重新签发令牌。
- 吊销（revoked）为不可逆措施，用于严重违规、数据滥用、企业注销；`app_id` 永久保留，
  相关审计数据保留 180 天。
- 失效传播：数据库状态更新后写 Redis 吊销名单（TTL 覆盖 access_token 剩余寿命），
  网关校验缓存 30 秒内失效，端到端最迟 60 秒生效。

## 2. 鉴权

### 2.1 两种模式

| 模式 | 适用场景 | 用户参与 | 令牌 | refresh_token |
| --- | --- | --- | --- | --- |
| `client_credentials` | 机器对机器，访问应用所属企业自己的数据 | 无 | access_token 2 小时 | 不签发（按 RFC 6749 §4.4.3，凭 client 凭证重新换取） |
| `authorization_code` + PKCE | 代表会员用户操作，需用户同意 | 有 | access_token 2 小时 | 30 天，一次性轮换 |

两种模式共用同一套 scope 校验与令牌表；`authorization_code` 额外绑定 `subject_user_id`，
`client_credentials` 的 `subject_user_id` 为空，仅代表应用本身。

### 2.2 client_credentials

```http
POST /oauth/token
Content-Type: application/x-www-form-urlencoded
Authorization: Basic base64(app_id:client_secret)

grant_type=client_credentials&scope=bookings%3Aread%20events%3Aread
```

```json
{
  "access_token": "osp_at_9m2K...（仅此一次返回）",
  "token_type": "Bearer",
  "expires_in": 7200,
  "scope": "bookings:read events:read",
  "issued_at": "2026-12-11T02:00:00Z"
}
```

请求的 scope 必须是应用已获批 scope 的子集，否则返回 `invalid_scope`；未传 scope 时
按应用全部已获批 scope 签发。`expires_in` 固定 7200 秒。

### 2.3 authorization_code + PKCE

```http
GET /oauth/authorize?response_type=code
    &client_id=app_7f3k2m9q4t8v1x6b0n5c
    &redirect_uri=https%3A%2F%2F%7Btenant-domain%7D%2Foauth%2Fcallback
    &scope=bookings%3Aread%20company_profile%3Aread
    &state=6f1c0d2e9a
    &code_challenge=Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6J7k8L9z0X1c
    &code_challenge_method=S256
```

同意页展示应用名称、所属会员企业、逐条 scope 的中文名称与数据范围、授权有效期，
会员用户确认后回调 `redirect_uri` 并附带一次性 `code`（10 分钟有效、仅可使用一次、
绑定 `client_id` + `redirect_uri` + `code_challenge`）。换取令牌：

```http
POST /oauth/token
Content-Type: application/x-www-form-urlencoded

grant_type=authorization_code&code=oc_8f2...&redirect_uri=...&client_id=app_...
&code_verifier=<43~128 位随机串>
```

校验 `BASE64URL(SHA256(code_verifier)) == code_challenge`，不匹配返回 `invalid_grant`。
refresh_token 30 天有效且一次性轮换：每次刷新返回新 refresh_token 并把旧的标记为已用；
检测到旧 refresh_token 再次使用时，视为泄漏，撤销整条令牌链并要求重新授权。

### 2.4 令牌格式、存储与校验

采用不透明令牌（opaque token），不使用 JWT：需要即时吊销与 scope 收窄，JWT 的自包含
特性反而要求额外的吊销名单。令牌格式 `osp_at_` / `osp_rt_` + 32 字节随机数的 base64url，
只在签发响应中出现一次。

```sql
CREATE TABLE oauth_token (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id          text NOT NULL REFERENCES open_app(app_id),
    org_id          uuid NOT NULL,
    token_hash      bytea NOT NULL UNIQUE,   -- sha256(令牌明文)，唯一索引用于等值查找
    token_prefix    text NOT NULL,           -- 前 12 位，仅供控制台展示与排查
    token_type      text NOT NULL CHECK (token_type IN ('access','refresh')),
    grant_type      text NOT NULL,
    scopes          text[] NOT NULL DEFAULT '{}',
    subject_user_id uuid,                    -- authorization_code 时为用户，机器模式为空
    parent_token_id uuid,                    -- refresh 轮换链
    issued_at       timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL,
    revoked_at      timestamptz,             -- 非空即失效
    last_used_at    timestamptz
);
```

校验顺序：令牌哈希等值查找 → 未过期且未吊销 → 应用状态为 `active` → 令牌 scope 与
应用当前 scope 取交集后仍覆盖所需 scope → 数据访问限定在 `org_id` 内。任一步失败分别
返回 401 或 403，不泄漏具体失败原因。

数据库只存哈希：拿到库快照也无法重放令牌；日志与审计只记录 `token_prefix`，不记录明文。

### 2.5 错误码

| 场景 | HTTP | error |
| --- | --- | --- |
| client 凭证错误 | 401 | `invalid_client` |
| code/verifier/refresh 无效或已用 | 400 | `invalid_grant` |
| 请求 scope 超出获批范围 | 400 | `invalid_scope` |
| 令牌缺失/过期/已吊销 | 401 | `invalid_token`（附 WWW-Authenticate） |
| 令牌有效但 scope 不足 | 403 | `insufficient_scope` |
| 跨 org 访问 | 404 | 统一按不存在处理，避免枚举 |

## 3. scope

scope 是应用可调用数据与操作的唯一授权单位，决定应用能访问哪些数据、能不能写。本节给出
命名规则、读写分类、会员授权口径、最小授权与变更复审要求，并嵌入 13 项清单；
`scopes/scopes.json` 为机器可读副本，`scopes/scope-list.md` 为清单表，三者逐项一致。

### 3.1 命名规则

- 格式固定为 `<资源>:<动作>`：全小写 ASCII，冒号前后不加空格，匹配正则
  `^[a-z][a-z0-9_]*:(read|write|manage)$`；资源段取清单中已登记的业务名词
  （`company_profile` 为既定固定名），动作段只允许 `read`、`write`、`manage`。
- 不使用通配符（如 `events:*`）、`all`、`admin`、`export` 等粗粒度名称；金额计算、
  支付、合同、发票与会员敏感信息批量导出不设 scope（见第 0 节「明确不开放」）。
- 名称一经发布不复用、不改义；新增、改名或调整数据范围都按 3.4 的变更复审执行。
- 沿用 `open_app.scopes` 数组字段，单应用最多 13 项，与表结构约束
  `cardinality(scopes) <= 13` 及本清单条数一致。

### 3.2 读写分类

按动作语义分读、写两类，并映射到第 4 节的限流分级：

| 分类 | 判定 | 限流分级 | 条目数 |
| --- | --- | --- | --- |
| 读 | 动作 `read`，只读数据、不改变状态 | 读 60 次/分 | 8 |
| 写 | 动作 `write` 或 `manage`，创建、修改、删除或管理配置 | 写 10 次/分 | 5 |

`manage` 仅用于 `webhooks:manage`（订阅与签名密钥管理），按写接口计数与审计。
读写分类与是否需会员授权相互独立：读接口也可能需要会员授权（如 `members:read`）。

### 3.3 会员授权口径

- `需会员授权=是`（10 项）：除平台审核外，还需会员企业管理员在授权页显式确认；
  `authorization_code` + PKCE 场景由会员用户本人在同意页逐条确认，同意页展示中文名与数据范围。
- `需会员授权=否`（3 项：`events:read`、`company_profile:read`、`usage:read`）：
  只依赖平台审核，仅限公开信息或本 app 自身数据，仍以应用获批 scope 为上限。
- `client_credentials` 只代表应用本身，只能使用企业管理员已确认且已获批的 scope 子集；
  数据访问始终按 `org_id` 收敛到应用所属会员企业。
- 默认不授予：应用只能使用清单内条目，请求超出获批 scope 返回 `invalid_scope`（400），
  令牌 scope 不足返回 `insufficient_scope`（403），跨 org 访问统一按不存在（404）处理。

### 3.4 最小授权与变更复审

- 申请时按「业务必要」逐条勾选并写明用途；审核员按最小必要裁剪：能只读不批写，
  能用 `events:read` 不批 `events:write`；企业管理员与第三方合作方应用适用同一规则。
- 新增 scope、把 `需会员授权` 由否改为是、扩大数据范围或改变语义，必须提交变更单重新审核，
  审核通过前新 scope 不生效、旧配置继续服务，不得静默扩权；回调地址变更同样重新审核。
- 删除或收窄 scope 属安全收敛，可立即生效并记审计；令牌保存签发时的 `scopes` 快照，
  每次校验与应用当前 scope 取交集，收窄后旧令牌不再被放行。
- scope 的审批与变更写审计（操作人、时间、前后对比、审核单号），保留 180 天；
  应用暂停或吊销时其令牌立即失效（见 1.2 状态机）。

### 3.5 清单（13 项）

共 13 项：读 8 项、写 5 项，其中 10 项需会员授权。下表与 `scopes/scope-list.md`、
`scopes/scopes.json` 逐项一致。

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

## 4. 限流

### 4.1 分级

按 `app_id` 与接口分级，默认额度如下；企业可在合同内申请上调，但读/写比例保持 6:1。

| 分级 | 接口 | 额度 | 突发容量 |
| --- | --- | --- | --- |
| 读 | GET 类业务接口 | 60 次/分 | 60 |
| 写 | POST/PATCH/DELETE 类业务接口 | 10 次/分 | 10 |
| 鉴权 | `/oauth/token`、`/oauth/revoke` | 20 次/分 | 20 |
| Webhook 管理 | 订阅与密钥接口 | 10 次/分 | 10 |

### 4.2 算法

令牌桶，Redis + Lua 原子执行：桶容量等于突发容量，读桶每秒补 1 个令牌，写桶每 6 秒补
1 个令牌。key 为 `rl:{app_id}:{read|write|auth}`，TTL 120 秒，避免冷 key 堆积。另设
`org_id` 级日配额（默认 20 万次/日）作为第二道闸，防止单一企业多应用叠加打满平台。

### 4.3 超限响应

```http
HTTP/1.1 429 Too Many Requests
Retry-After: 17
X-RateLimit-Limit: 60
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1765000060
Content-Type: application/json

{"error":"rate_limited","error_description":"read quota exceeded",
 "limit":60,"window_seconds":60,"retry_after":17,"request_id":"req_01J9..."}
```

`Retry-After` 取整秒向上取整，表示最早可重试时间；重置时间与响应体一致，便于客户端
自行退避。

### 4.4 降级

Redis 不可用时降级为进程内令牌桶，额度按 50% 收紧并标记审计 `degraded=true`，同时
告警；选择可用性优先，避免缓存故障放大为全平台 429。恢复后 60 秒内回到分布式计数。

## 5. Webhook

### 5.1 事件清单

| 事件类型 | 触发时机 | 载荷关键字段 | 所需 scope | 含个人信息 |
| --- | --- | --- | --- | --- |
| `event.published` | 活动发布 | event_id、标题、起止时间、场地 | `events:read` | 否 |
| `event.updated` | 活动信息变更 | event_id、变更字段名列表 | `events:read` | 否 |
| `event.cancelled` | 活动取消 | event_id、取消原因码 | `events:read` | 否 |
| `booking.confirmed` | 预订确认 | booking_id、space_id、起止时间 | `bookings:read` | 否 |
| `booking.rescheduled` | 预订改期 | booking_id、原/新起止时间 | `bookings:read` | 否 |
| `booking.cancelled` | 预订取消 | booking_id、取消方（企业/平台） | `bookings:read` | 否 |
| `lead.created` | 新商机进入 | lead_id、来源、需求摘要 | `leads:read` | 是（联系人已脱敏） |
| `lead.assigned` | 商机指派 | lead_id、受理方公开名 | `leads:read` | 否 |
| `company_profile.updated` | 企业档案变更 | org_id、变更字段名列表 | `company_profile:read` | 否 |
| `member.joined` | 成员加入企业 | member_id、显示名、职位 | `members:read` | 是（仅基础信息） |

载荷统一信封：`id`（事件 ID）、`type`、`version`（事件 schema 版本）、`occurred_at`、
`org_id`、`data`。不含金额、证件号与完整联系方式。

### 5.2 订阅与端点校验

创建订阅时平台向回调地址发送 `challenge` 参数，端点原样回显后才置为启用；回调地址
仅允许 HTTPS 443，不允许重定向到其他主机，禁止解析到内网与保留地址段（地址段清单在
实现中集中维护，随云厂商元数据更新）。

### 5.3 签名

请求头：

```text
X-Webhook-Id: whd_01J9Z7A2...
X-Webhook-Event: booking.confirmed
X-Webhook-Timestamp: 1765000000
X-Webhook-Signature: t=1765000000,v1=534d0714...（64 位小写十六进制）
```

签名串为 `{timestamp}.{raw_body}`，算法 HMAC-SHA256，密钥为该应用独立的 Webhook
签名密钥。接收方必须用原始请求体字节验签，不能先反序列化再重新序列化；时间戳容忍
窗口 300 秒，超出即拒绝；比较使用定长比较函数。密钥轮换提供 24 小时双密钥窗口：
新密钥生效后，旧密钥在窗口内仍可通过验签，窗口结束自动失效。

参考实现与固定测试向量见 `webhook/sign_verify.py` 与 `tests/test_webhook_sign.py`；
示例代码可直接运行，向量与算法常量在测试中逐字节校验。

### 5.4 重试

首次投递失败后最多再试 5 次，合计最多 6 次，全部落在 24 小时内：

| 尝试 | 相对首次的间隔 | 累计 |
| --- | --- | --- |
| 1 | 0 | 0 |
| 2 | 60 秒 | 1 分 |
| 3 | 300 秒 | 6 分 |
| 4 | 1800 秒 | 36 分 |
| 5 | 7200 秒 | 2 小时 36 分 |
| 6 | 21600 秒 | 8 小时 36 分 |

实际间隔叠加 ±20% 抖动，避免同时重试造成尖峰。2xx 视为成功；408、425、429 与 5xx
重试；其余 4xx 不重试；返回 410 时直接停用该订阅并通知企业管理员。单次投递超时 10 秒，
响应体忽略。

### 5.5 去重与顺序

- `event_id` 在事件产生时生成一次（UUIDv7），同一事件投递到多个端点时保持不变；
  `X-Webhook-Id` 是投递 ID，每次尝试不同，仅用于排查。
- 平台侧对 `(endpoint_id, event_id)` 建唯一索引，避免重复入队。
- 消费端必须在 24 小时内按 `event_id` 去重（`webhook/delivery_policy.py` 的
  `EventDeduplicator` 给出参考实现）；平台按至少一次（at-least-once）投递，不承诺全局
  顺序，需要顺序时按 `occurred_at` 与业务版本号自行合并。

## 6. 审计与配额看板

### 6.1 审计字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | uuid | 主键 |
| `request_id` | text | 贯穿网关与应用的请求 ID |
| `app_id` / `org_id` | text / uuid | 调用方 |
| `token_prefix` | text | 令牌前 12 位，不存明文 |
| `actor_type` | text | `app` 或 `member` |
| `subject_user_id` | uuid | 代表用户操作时记录 |
| `method` / `path_template` | text | 路径模板而非原始路径，避免高基数 |
| `scope_used` | text | 本次调用命中的 scope |
| `status_code` / `latency_ms` | int | 结果与耗时 |
| `ip` / `user_agent` | inet / text | 来源信息，保留 180 天 |
| `request_bytes` / `response_bytes` | int | 仅计数，不存内容 |
| `rate_limited` / `degraded` | bool | 是否被限流、是否降级计数 |
| `occurred_at` | timestamptz | 按月分区键 |

审计表按月分区，保留 180 天，只追加不修改；不记录请求体、响应体与令牌明文。

### 6.2 配额看板

字段：`app_id`、`org_id`、当前窗口读写用量与上限、剩余额度、重置时间、24 小时调用量、
错误率、P95 延迟、限流命中次数、Webhook 投递成功率与积压数。数据每分钟聚合一次，
看板只对应用所属企业的管理员与本应用负责人可见。

```http
GET /open/v1/apps/{app_id}/usage?window=1m&range=24h
```

### 6.3 告警

- 单应用 5 分钟内 429 超过 50 次；
- 鉴权失败率 5 分钟内超过 10%；
- Webhook 连续 20 次投递失败或积压超过 1000 条；
- 审计写入延迟超过 60 秒（说明审计链路故障，需立即排查）。

## 7. 网关选型

全部部署在客户自有云账号。对比自建、Apache APISIX、Kong Gateway OSS、Higress，
按部署方式、许可证、插件生态、运维成本四项必比维度，追加鉴权限流适配与可观测性。

| 候选方案 | 部署方式 | 许可证 | 插件生态 | 运维成本（估算） | 结论 |
| --- | --- | --- | --- | --- | --- |
| 自建（FastAPI 中间件 + Nginx） | 随应用部署 | 自有代码 + BSD-2 | 无插件市场 | 0.5 人月/月 | 一期过渡 |
| Apache APISIX 3.x | 独立数据面 + etcd | Apache-2.0 | Lua/Go/Wasm 插件丰富 | 0.3 人月/月 | 推荐 |
| Kong Gateway OSS 3.x | 独立数据面 + PG/DB-less | Apache-2.0 | 插件多，部分仅企业版 | 0.4 人月/月 | 备选 |
| Higress 1.x | Envoy + Istio，K8s 原生 | Apache-2.0 | Wasm 插件 | 0.6 人月/月 | 暂不选 |

结论：一期在应用内实现鉴权、Redis 令牌桶限流与审计，保证按期上线；二期接入 APISIX
作为统一入口，把按 `app_id` 的读写分级限流、IP 白名单与指标前移，应用侧保留业务配额
校验作为第二道闸。切换按 `app_id` 灰度，DNS 权重回切即可回滚。详细对比、部署拓扑与
风险见 `docs/gateway-comparison.md`。

## 8. 实施计划与风险

| 阶段 | 内容 | 产出 |
| --- | --- | --- |
| 第 1–2 周 | 表结构、应用审核流、令牌签发与校验 | 可申请、可签发、可吊销 |
| 第 3–4 周 | 限流、审计、配额看板 | 可计量、可告警 |
| 第 5–6 周 | Webhook 投递、签名、重试与去重 | 事件可订阅 |
| 第 7–10 周 | APISIX 接入与灰度 | 网关统一入口 |

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| IAM 工单延期 | 授权页无法取到真实角色 | 接口桩先行，契约不变 |
| 会员企业滥用读接口 | 平台负载升高 | 读写分级 + org 日配额 + 审计告警 |
| Webhook 端点不稳定 | 事件积压 | 24 小时 6 次退避 + 死信通知 + 手动重放 |
| 密钥泄漏 | 数据越权 | 双密钥分离、哈希存储、轮换窗口、吊销 60 秒生效 |
