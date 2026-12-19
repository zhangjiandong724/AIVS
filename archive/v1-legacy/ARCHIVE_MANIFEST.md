# V1 旧版方案与原型归档清单（Archive Manifest）

- **归档时间**：2026-12-19
- **归档原因**：经深度红队审查，V1 方案文档（`AIVS_AI视频创意生产系统完整方案.md`）存在生产拓扑一刀切、先批量生视频后配音导致的严重声画脱节与算力浪费、拟人化八部门上下文衰减、剪辑层缺少可编辑工程导出、未做 4080 显存仲裁与商业审片闭环等 10 项结构性硬伤；V1 原型为单文件 `studio.json` + 固定 5 镜模板 + 15MB Base64 上传架构，无法承载真实多模态媒体制片流水线。经确认全面升级并定稿为 **AIVS 2.0 工业级方案**，旧版全量无损封存备查。
- **校验结论**：迁移前文件数 `19`，归档后文件数 `19`，SHA-256 集合全量一致（`HASH_MATCH = True`）。

## 归档保留参考价值说明

1. **视觉基因可复用**：`prototype/public/styles.css` 与 `prototype/scripts/make-art.mjs`（深色专业影视工作室审美与 3D 胶片视觉元素）将作为 AIVS 2.0 Next.js 前端工作台的视觉基调参考。
2. **数据与服务端不继承**：`prototype/server.mjs`、`prototype/lib/planner.mjs`、`prototype/data/studio.json` 彻底封存，由 AIVS 2.0 的 `FastAPI + SQLite(WAL) + Pydantic v2 + 异步任务队列` 架构替代。

## 文件清单与 SHA-256 校验值

| 归档相对路径 | 大小 (Bytes) | SHA-256 |
|---|---:|---|
| `AIVS_AI视频创意生产系统完整方案.md` | 18,880 | `36F47FF8B7ED163DA990BEA19B763FD8A1FCE98CF4C7BDC67B8591DB10BAE672` |
| `prototype/.gitignore` | 31 | `9E8C6809189121AE970DB33684D520F40194561EA6DB86296AD514F7DE30848F` |
| `prototype/README.md` | 2,197 | `8C9FBCED269A399075B5F54A06A498F010BA5AF1A7F27FE672040A82FC9F8F67` |
| `prototype/package.json` | 287 | `02BBE0B00202A654DE933B44209CE9EEB63D2EE6C7BB94C15C3864CCCA3E2622` |
| `prototype/server.mjs` | 10,151 | `83BAB4DF9E7BFEEA0C3B8A1B5497A7466B7906B2605E6A3A4B72E0D098708309` |
| `prototype/data/studio.json` | 12,648 | `C3AABD9B3AF84BA4AC7A01301F0FC0EC23F4494F1A0A4B7401256A02E20F688E` |
| `prototype/lib/planner.mjs` | 9,453 | `F540A654EC409529863FB86B92FB7951FC9B13444793DE50310C7DFA526D16BD` |
| `prototype/lib/samples.mjs` | 4,671 | `889C2F99A355F635B4A2C3E476589B4224230AE316C4346F74049BC6CFB805E1` |
| `prototype/public/index.html` | 538 | `A9EC8EB009C28EA0AFF40853A5B1822650A9ECF291FD1D5C6A2AB9DA9A2BA099` |
| `prototype/public/app.js` | 32,966 | `C652EA67CE8AF99DD1CF8AF014ED597ED307939F9257AD708EADB8CC5BEFE8E5` |
| `prototype/public/styles.css` | 16,363 | `3CE4416C223163C2F622F5535799DD88B69D3C0E37D72F25313B1BB347409C12` |
| `prototype/public/art/amber-product.svg` | 1,416 | `61F595B59E935C4CE3CEE146D879EAA11837BB00583527C01CAA67B3123A012F` |
| `prototype/public/art/dusk-city.svg` | 1,140 | `B39DC827E64CF61438BD1E843B528E34A9FF1F076CD8CE66AF8FF095DF836DC9` |
| `prototype/public/art/film-ribbon.svg` | 447,173 | `DD9B7F3B54A9E80EA18FB08A9F08015AA3DBEDBC4F91C574B2E65E1F56C86B46` |
| `prototype/public/art/mark.svg` | 349 | `2E6ECA1EEE2BF7A8C908982EC2875F7E410E831B89AF44D430135C57AB034562` |
| `prototype/public/art/studio-arch.svg` | 1,403 | `CAA16A429AF5009AA0DC7C06CB289292038DA521270D95570933523508488B7C` |
| `prototype/scripts/make-art.mjs` | 6,339 | `283B6ABBA33E4DEAC95156C299C1EDDCADDAE95AA94C73DDECEBDF9C958EDA4B` |
| `prototype/test/planner.test.mjs` | 1,587 | `CF339F2687E6AE2E28933AD84C12FEA56568F9EBAA65D166885D9B51D4A2E2D9` |
| `prototype/test/server.test.mjs` | 2,791 | `8D4FDA816950873B447A754E1396BBBF16D3D2AA287809FBAE31DB156EF8F36E` |
