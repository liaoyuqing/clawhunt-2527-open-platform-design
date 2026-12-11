# 开放平台网关选型对比（草案 v0.1）

约束：全部组件部署在客户自有云账号，不出境；不引入按调用量计费的境外 SaaS；
一期约 100 家会员企业、峰值预估 50–100 QPS（估算依据：100 家企业 × 平均 1 QPS 突发），
网关可用性目标 99.9%。

## 对比表

| 候选方案 | 部署方式 | 许可证 | 插件生态 | 运维成本 | 鉴权限流适配 | 可观测性 | 结论 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 自建（FastAPI 中间件 + Nginx 入口） | 随应用进程部署，无独立数据面；Nginx 仅做 TLS 与转发 | 项目自有代码 + BSD-2-Clause（Nginx） | 无第三方插件市场，鉴权、限流、审计全部自研 | 估算 0.5 人月/月；组件少但每次规则变更都要发版，安全补丁自担 | 与业务同进程，OAuth 校验和令牌哈希查询方便；限流需依赖 Redis，跨实例一致性要自己保证 | 需自建指标与日志管道 | 适合一期快速上线；作为过渡层保留，不作为长期网关 |
| Apache APISIX 3.x | 独立数据面，2 副本 + etcd 3 节点；也可 standalone 模式（YAML 配置，免 etcd） | Apache-2.0 | Lua 插件 + 外部插件（Go/Python/Java/Wasm），内置 jwt-auth、key-auth、hmac-auth、limit-count、limit-req、prometheus | 估算 0.3 人月/月；2 副本资源约 2C2G 起，etcd 3 节点各 1C1G | 原生支持 JWT/Key/HMAC 认证与按 key 限流；自定义 OAuth 校验可写成 Lua/Go 插件或前置鉴权服务 | 内置 Prometheus 指标、访问日志、链路追踪插件 | **推荐**：许可证宽松、资源占用低、限流插件成熟，能覆盖本期全部需求 |
| Kong Gateway OSS 3.x | 独立数据面，2 副本 + PostgreSQL 或 DB-less 声明式配置 | Apache-2.0（部分企业能力需商业版） | Lua/Go/Wasm 插件，插件数量多；部分高级插件仅企业版 | 估算 0.4 人月/月；依赖数据库时多一套 PG 运维，DB-less 需配置下发流程 | key-auth、jwt、rate-limiting 成熟；OAuth2 插件自带但定制空间小于 APISIX | 内置 Prometheus、日志插件 | 备选：团队已有 Kong 经验时可选，注意避开企业版功能依赖 |
| Higress 1.x | 基于 Envoy + Istio，Kubernetes 原生；控制面与数据面分离 | Apache-2.0 | Wasm 插件为主，兼容部分 Nginx Ingress 注解 | 估算 0.6 人月/月；需要 K8s 与 Istio 运维能力 | 认证鉴权依赖 Wasm 插件与外部授权服务；限流能力可用但配置心智高 | Envoy 指标体系完善 | 客户已全面上 K8s 且团队熟悉 Istio 时再考虑；本期不选 |

维度说明：部署方式、许可证、插件生态、运维成本四项为必比维度；鉴权限流适配与
可观测性为本项目追加维度。运维成本为按 2 副本 + 依赖组件估算的人月投入，
不代表实测压测结论；上线前需在客户环境做基准测试（目标：单副本 500 QPS、P99 < 50ms）。

## 结论与分阶段落地

1. **一期（第 1–6 周）**：应用内实现 OAuth 校验、Redis 令牌桶限流与审计落库，
   Nginx 只做 TLS 终止与请求体大小限制，保证开放平台能随业务工单上线。
2. **二期（第 7–10 周）**：接入 Apache APISIX 作为统一入口，把鉴权前置、
   按 app_id 的读/写分级限流、IP 白名单、Prometheus 指标迁到网关；应用侧保留
   业务级配额校验作为第二道闸。
3. **切换方式**：APISIX 与旧入口并行一周，按 app_id 灰度切流；回滚只需把 DNS/负载
   均衡权重切回旧入口。

## APISIX 部署拓扑（目标态）

- 入口：客户云负载均衡（HTTPS 443）→ APISIX 2 副本（跨可用区）。
- 配置：etcd 3 节点，仅内网访问；配置变更走 GitOps 审核后写入。
- 鉴权：APISIX 调用内部 `/internal/oauth/introspect` 校验令牌与 scope；
  校验结果按令牌哈希缓存 30 秒，吊销时通过消息通道主动失效。
- 限流：`limit-count` 按 `app_id + 接口分级` 计数，Redis 集群存储计数；
  key 形如 `rl:{app_id}:{read|write}`。
- 审计：APISIX 访问日志写入内部日志管道，应用侧再补业务审计（scope、org_id）。
- 出站：不配置任何境外上游，插件市场仅使用本地镜像仓库分发的插件。
## 参考资料与访问日期

以下链接用于核对许可证与插件能力，访问日期均为 2026-12-11：

- Apache APISIX 官方站点：https://apisix.apache.org/
- Apache APISIX 许可证（Apache-2.0）：https://github.com/apache/apisix/blob/master/LICENSE
- Apache APISIX limit-count 插件：https://apisix.apache.org/docs/apisix/plugins/limit-count/
- Kong Gateway OSS 官方站点：https://konghq.com/products/kong-gateway
- Kong 开源仓库与许可证：https://github.com/Kong/kong/blob/master/LICENSE
- Higress 官方站点：https://higress.io/
- Higress 仓库与许可证：https://github.com/alibaba/higress/blob/main/LICENSE
- Nginx 许可证（BSD-2-Clause）：https://nginx.org/LICENSE

许可证结论以各仓库 LICENSE 文件为准；若客户环境使用企业版或托管服务，需另行核对商业条款。
