# L1 Decision QA 设计包

本包对应 `L1_DECISION_TYPES_20261116_V1`，仅供设计和后续实现审查。

- `source_workflow.html`：用户原始六模块框架副本；本版只拟实现 L1。
- `prompt_templates.json`：英文问题族、0–4 标尺、二项／六项／八项选项。
- `design_contract.json`：解析、未知、融合、候选规则和独立待授权预算。
- `fixed_scope.json`、`fixed_windows.json`：既有 QV20／Mr.HiSum20 与无 GT 的时间窗、功能抽样。
- `source_inputs/`：既有输入元数据副本；不代表本轮重新解码或核验所有像素。
- `source_manifest.json`：旧源码、对照预测和输入文件哈希；这些来源保持只读。
- `cpu_sampling_audit.json`：时间窗覆盖核算。
- `validate_design.py`、`cpu_contract_receipt.json`：CPU 文档一致性检查及收据，不是模型验收。
- `manifest.json`：本包文件 SHA256，不含 manifest 自身。

完整方案见 [实现方案](../../../highlightjev_l1_decision_qa_implementation_plan_2026-11-16.md)。

未来推理均 `execution_authorized=false`。当前没有新模型输出，不应将设计 JSON 当作可启动配置。
