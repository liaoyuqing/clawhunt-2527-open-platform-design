# 会员空间平台开放平台设计草案

面向会员空间平台二期的开放平台设计：应用模型、OAuth 2.0 鉴权、按应用与接口分级的
限流、Webhook 事件与 HMAC-SHA256 签名、调用审计与配额看板，以及客户自有云内的网关
选型。配套一份可运行的 Python 签名验签参考实现与固定测试向量。

## 交付物

| 交付物 | 路径 | 说明 |
| --- | --- | --- |
| 开放平台设计文档 | `docs/open-platform-design.md` | 6 个核心部分：应用模型、鉴权、scope、限流、Webhook、审计与配额；网关选型另列非核心章节 |
| scope 清单表 | `scopes/scope-list.md`、`scopes/scopes.json` | 13 项，逐项写数据范围与是否需会员授权 |
| 签名验签示例与测试向量 | `webhook/sign_verify.py`、`tests/test_webhook_sign.py` | 仅标准库，固定向量逐字节校验 |
| 投递策略参考实现 | `webhook/delivery_policy.py`、`tests/test_delivery_policy.py` | 24 小时内最多 6 次、退避间隔、event_id 去重 |
| 网关选型对比表 | `docs/gateway-comparison.md` | 4 个候选方案 × 6 个维度 |
| 接口草案 | `docs/openapi-draft.yaml` | OpenAPI 3.0.3，8 条路径 / 9 个操作，供工单拆分 |
| 签名演示脚本 | `scripts/run_demo.py` | 一条命令跑签名 → 验签通过 → 篡改失败 |

## 运行环境

- Python 3.11+（本仓库在 3.11.9 上实测）。
- 运行时零第三方依赖：签名、验签、退避与去重只用标准库 `hashlib`、`hmac`、`re`、`time`。
- 测试依赖 pytest 8.3.4、PyYAML 与 openapi-spec-validator（`requirements-dev.txt`），
   仅用于校验 `docs/openapi-draft.yaml`。仓库不含服务端、数据库与任何外部调用，
  测试不联网、不读环境变量、不需要账号。

## 安装与运行

```bash
python -m pip install -r requirements-dev.txt   # 已有 pytest 可跳过
python -m pytest -W ignore                      # 运行全部测试（抑制第三方弃用警告）
python scripts/report_contract.py               # 打印文档契约实测计数
python scripts/run_demo.py                      # 签名、验签、篡改失败三段演示
```

预期输出（本仓库实测）：

```text
$ python -m pytest -W ignore
52 passed

$ python scripts/report_contract.py
design_core_sections=6
design_core_sections_match_ac=true
scopes_total=13
gateway_dimensions=6
gateway_option_rows=4

$ python scripts/run_demo.py
signature header: t=1765000000,v1=<64 位十六进制>
verify(original) -> True
verify(tampered) -> False: <失败原因>
```

pytest 末行会附带耗时（本次实测见 `docs/checks/pytest.log`），用例数与退出码不受影响。

完整输出分别见 `docs/checks/pytest.log` 与 `docs/checks/doc-contract.log`（日志末行含
`EXIT=0`）。日志由 `python -m pytest -W ignore` 生成，用于抑制本机全局安装的
pytest-asyncio 与 openapi-spec-validator 的弃用警告、避免把第三方库路径写进仓库日志；
直接运行 `python -m pytest` 时这些警告仍可能出现，不影响用例结果。

## 签名与验签的最小用法

```python
from webhook.sign_verify import build_signature_header, verify_signature

signing_key = "whsec_example"
timestamp = 1765000000
body = b'{"id":"evt_01","type":"booking.confirmed"}'

header = build_signature_header(signing_key, timestamp, body)   # 发送端
verify_signature(signing_key, header, body, now=timestamp + 5)  # 接收端，失败抛 SignatureError
```

接收端必须用原始请求体字节验签；时间戳容忍窗口默认 300 秒；密钥轮换期可传
`previous_secret` 兼容旧密钥。

## 目录结构

```text
docs/open-platform-design.md   设计文档（6 个核心部分 + 网关选型）
docs/gateway-comparison.md     网关选型对比与部署拓扑
docs/openapi-draft.yaml        接口草案（OpenAPI 3.0.3）
docs/checks/                   实测日志（pytest、文档契约）
scopes/scope-list.md           scope 清单表（13 项）
scopes/scopes.json             清单的机器可读副本
webhook/sign_verify.py         HMAC-SHA256 签名与验签
webhook/delivery_policy.py     重试节奏、状态码判定、event_id 去重
tests/                         52 个用例，覆盖向量、边界、文档契约、scope 清单与 openapi 草案
scripts/report_contract.py     文档契约计数
scripts/run_demo.py            签名与验签演示
```

## AC 与证据

| AC | 内容 | 证据 |
| --- | --- | --- |
| AC1 | 设计文档含应用模型、鉴权、scope、限流、Webhook、审计 6 部分 | `docs/open-platform-design.md` 第 1–6 节（含 13 项 scope 清单）；`tests/test_docs_contract.py` 的 6 部分标题、scope 清单嵌入与关键口径断言；`docs/checks/doc-contract.log` |
| AC2 | scope ≥10，每项含数据范围与是否需授权 | `scopes/scope-list.md`（13 项）、`scopes/scopes.json`；清单条目与 Markdown 一致性测试 |
| AC3 | 签名验签示例可运行、附测试向量且验签通过 | `webhook/sign_verify.py`、`tests/test_webhook_sign.py`（固定向量 `534d0714...`）；`docs/checks/pytest.log` |
| AC4 | 网关对比表 ≥4 维度 | `docs/gateway-comparison.md`（4 方案 × 6 维度）；维度与候选行解析测试 |

## 后续工单拆分建议

1. 应用 CRUD 与审核流：`open_app` 表、状态机、回调地址校验、scope 变更复审。
2. OAuth 服务端：`client_credentials` 与 `authorization_code`+PKCE、令牌哈希存储、吊销与轮换。
3. 限流中间件：Redis 令牌桶、按 `app_id` 与读写分级、429 与 `Retry-After` 响应头。
4. Webhook 投递器：事件总线、HMAC 签名、指数退避、`event_id` 去重与死信队列。
5. 审计与配额看板：调用日志管道、按应用聚合、配额余量与告警规则。

## 评审待拍板

- 限流起步值是否采用读 60 次/分、写 10 次/分。
- scope 默认授予策略：建议默认不授予、按需申请并由会员管理员确认。
- Webhook 重试上限是否固定为 24 小时内 6 次。
- 网关是否有既有运维偏好（影响 APISIX 与 Kong 的最终选择）。

## 边界与假设

- S2-IAM 尚未交付：设计按 `IamAdapter` 接口桩假设角色与数据范围，契约固定，替换实现
  不影响调用方。
- 不开放金额计算、支付、合同与会员个人敏感信息批量导出；不设对应 scope。
- 所有示例中的企业、人员、预订与事件数据均为虚构；仓库不含任何真实凭据或客户名称。
- 本仓库是设计与参考实现，不是可部署网关；APISIX 接入为二期计划，文中资源与运维估算
  已标注为估算，实施前需在客户环境做基准测试。
