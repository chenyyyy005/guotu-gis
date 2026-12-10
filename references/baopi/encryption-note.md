# GisqTxtEncrypt 加密说明

## 背景

自然资源部资格中心的部分上报通道要求勘测定界 TXT 文件**加密为 .jmtxt 格式**后才能上传。加密工具是 `GisqTxtEncrypt.exe`，由部委或其授权单位分发。

## 本 skill 的立场（硬约束）

**本 skill 不提供、不打包、不调用 GisqTxtEncrypt.exe。**

原因：
1. **专有二进制**：该 exe 是自然资源部资格中心专有工具，非开源，不允许重分发。
2. **平台限制**：Windows 二进制，无法跨平台（Linux/macOS）运行。
3. **合规风险**：擅自打包分发可能违反部委软件使用规定。

本 skill **只负责生成明文 TXT**。加密环节由用户自行完成。

## 用户如何获取加密工具

用户需通过以下渠道之一获取 GisqTxtEncrypt.exe：
1. 所在单位的信息中心/自然资源局统一发放。
2. 部系统（如自然资源部政务服务平台、省级自然资源厅上报系统）的下载页面。
3. 部委组织的培训材料附带。

**本 skill 无法代为获取。** 若用户没有该工具，建议先与上级上报管理部门确认获取渠道。

## CCTool 原版的调用方式（仅供参考，不复制）

CCTool 的 `FeatureClass2TXT.xaml.cs` 在 line 672-710 调用加密工具：

```
GisqTxtEncrypt.exe --input <明文.txt> --output <密文.jmtxt>
```

- 输入：明文 TXT（本 skill 生成的产物）
- 输出：加密后的 .jmtxt 文件
- 可选：输出到独立文件夹（原文件目录 + "_加密"）

加密失败时 exe 返回非零退出码，stderr 报错。

## 本 skill 的辅助行为

本 skill 的导出脚本（`featureclass_to_txt.py`）提供 `--open-folder` 选项：

```powershell
python scripts/baopi/featureclass_to_txt.py ... --open-folder
```

启用后，TXT 生成完毕自动打开输出目录的资源管理器窗口，方便用户：
1. 找到刚生成的明文 TXT。
2. 手动运行 GisqTxtEncrypt.exe 加密。
3. 上传加密后的 .jmtxt 到部系统。

## 常见问题

**Q：明文 TXT 能不能直接上报？**
A：取决于上报通道。部分通道接受明文 TXT（如一张图导入、内部交换），部分强制要求加密 jmtxt（如部资格中心勘测定界成果上报）。**用户需向上报系统管理员确认**。

**Q：加密失败怎么办？**
A：本 skill 不处理加密，无法诊断 GisqTxtEncrypt 的错误。常见原因：
- TXT 格式不符合契约（字段数/顺序错）→ 用本 skill 重新生成，核对字段。
- TXT 编码不对（部系统可能要求 GBK）→ 导出时加 `--encoding gbk`。
- 加密工具版本过旧 → 联系发放单位更新。

**Q：能不能绕过加密直接上报？**
A：不行。加密是部系统的数据完整性校验机制，绕过会导致上报被拒。本 skill 不提供任何绕过手段。
