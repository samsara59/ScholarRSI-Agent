// Illustrative records only. No source material from the user's database.
const thesisName='医学影像分类中的数据偏移与模型泛化';
const papers=[
 {id:'A',title:'类别不平衡下的少数类识别',venue:'MICCAI',type:'会议论文',tone:'blue',sections:[
 ['Introduction','Imbalanced class frequencies can conceal errors in the minority class.','Our approach maintains stable training dynamics.','We examine minority-class recognition under class imbalance.','终点指标能说明训练稳定吗？','结果表只包含分类表现，缺少训练过程的记录。','表 2 · 分类指标','表格按类别列出精确率与召回率，未记录逐轮损失。'],
 ['Methods','We combine class-aware sampling and loss reweighting.','Sampling alone accounts for the improvement.','The two adjustments are evaluated jointly.','采样的作用能单独归因吗？','需比较只采样、只加权与两者结合的结果。','§ 2.1 · 采样策略','方案记录了联合设置，没有独立消融。'],
 ['Results','We evaluate both models on a held-out split.','The method works at any imbalance ratio.','The evaluation is limited to the tested imbalance ratios.','覆盖了任意比例吗？','结论需限于实际测试范围。','附表 A · 实验条件','方案仅预设两档不平衡比例。']]},
 {id:'B',title:'跨中心影像分类的泛化评估',venue:'NeurIPS',type:'会议论文',tone:'purple',sections:[
 ['Introduction','Images from different hospitals vary in acquisition protocol.','The proposed method is robust to unseen hospitals.','We study variation across participating hospitals.','新中心是否真正独立？','训练和测试包含相同中心。先限制结论，再补独立测试。','§ 3.1 · 数据划分','中心 A 和 B 均进入训练集和测试集，患者互斥。'],
 ['Evaluation','We use patient-level splits within each hospital.','This protocol tests cross-site transfer.','This protocol tests performance on unseen patients at the same sites.','患者独立等于中心独立吗？','患者层面的留出不能回答未见中心问题。','表 1 · 中心分布','每个中心均有患者同时分配到两组，分组间患者不重复。'],
 ['Discussion','Scanner settings may affect the observed errors.','These findings justify unrestricted use.','Further tests are needed under different acquisition settings.','外推范围过大','限定实验条件，说明待评估的采集场景。','§ 4.2 · 研究限制','没有覆盖其他设备协议。']]},
 {id:'C',title:'分层评估与分类置信度校准',venue:'目标期刊待定',type:'期刊论文',tone:'green',sections:[
 ['Discussion','We report calibration curves for each subgroup.','All subgroups benefit equally.','We report subgroup-specific calibration without assuming equal benefits.','各组收益都相同吗？','已有分层描述，尚无组间差异的估计。','图 3 · 校准曲线','图中分层绘制了校准曲线，没有给出组间差异区间。']]}
];
const chapters=[
 ['绪论与研究问题','本研究关注类别分布与采集环境发生变化时，影像分类模型的评价边界。','两种分布偏移可以用同一个指标描述。','本文分别考察类别偏移与中心偏移，并比较两者对评价结果的影响。','研究问题需要拆开吗？','类别比例与采集环境是两个维度，应分别定义。','研究提纲 · 总问题','分别考察类别构成与采集中心。'],
 ['数据与统一评价协议','本章约定不同研究之间的比较条件。','所有实验结果均可直接汇总。','仅在划分单位与评价指标一致时比较结果。','不同研究的划分一致吗？','先核对患者、中心和指标的定义。','协议 · 划分单位','部分实验按患者划分，另一些按中心汇总。'],
 ['类别偏移下的稳健学习','本章讨论改变类别比例后，少数类识别的变化。','分类指标证明了训练过程的稳定性。','本章以少数类召回率评价分类表现，训练过程的稳定性另行验证。','终点指标支持训练稳定性吗？','需要逐轮训练曲线，或收窄结论。','论文 A · 表 2','只有训练结束后的分类结果。'],
 ['跨中心泛化与外部验证','为了分析采集环境变化对模型表现的影响，本章按影像来源中心对测试结果进行分层比较。训练集与测试集按患者划分，同一患者的影像仅出现在其中一组。','实验结果表明，模型可以泛化到未参与训练的新中心。','当前实验衡量的是已参与训练的中心内，对新患者的分类表现。模型在未见中心的表现仍需独立验证。','目前的划分能证明跨中心泛化吗？','中心 A 和 B 都参与了训练。患者没有重叠，但不存在完整留出的中心。建议缩小结论范围，并单列一项留一中心验证。','论文 B · § 3.1 数据划分','训练组与测试组均由中心 A、B 的患者组成。组间患者不重复。'],
 ['多维评价与置信度校准','识别正确率与预测置信度刻画模型的不同属性。','提高准确率必然改善校准。','本章分别报告分类表现和预测置信度校准结果。','两个指标能否互换？','准确率与置信度需要各自的度量。','论文 C · 图 3','曲线仅展示置信度与实际正确率的关系。'],
 ['综合讨论与研究边界','本章将类别构成、采集环境和校准放在同一问题下讨论。','三个研究已涵盖全部偏移情形。','现有研究分别考察三类因素，尚未验证多种偏移同时发生的情形。','联合偏移是否验证过？','补充章节之间的联系与尚未检验的交互影响。','综合讨论 · 对照表','当前研究均为分项验证。']
];
const refs=[
 ['R01','类别不平衡下的评价指标','方法笔记 · § 2','总体准确率与少数类召回率回答不同问题。比较时要写明各类别支持样本量。','A'],
 ['R02','跨中心评估中的数据划分','文献摘录 · 第 6 页','当目标是评价对未见中心的外推能力时，需明确该中心是否参与模型开发和选择。','B'],
 ['R03','分类置信度的分层校准','文献摘录 · 第 4 页','分组校准曲线应同时说明每一组的样本分布与分箱依据。','C']
];
const versions=[
 ['A1','A','论文 A · 初稿','引言 ¶2 · 导师批注','仅凭终点表格就写训练稳定，缺少过程曲线。','将稳定性结论限定为分类表现，过程验证单列。'],
 ['A2','A','论文 A · 修订稿','引言 ¶2 · 复核','同一处修改已删除过强声明，过程证据仍未补充。','同一篇论文的复核记录。'],
 ['B1','B','论文 B · 初稿','§ 3.1 · 审稿意见','患者划分不能证明未见中心泛化。','计划加入独立中心评估，尚无结果。'],
 ['C1','C','论文 C · 修订稿','讨论 ¶1 · 复核','分层曲线不足以判断各组收益相同。','区分描述结果与组间差异，补充不确定性。']
];
const exercises=[
 ['A','主实验 · 少数类表现','对照统一采样、类别采样与加权损失，划分和随机种子保持一致。','各类召回率、宏平均 F1 及重复试验区间','已整理终点结果，缺少逐轮训练日志。'],
 ['B','补充实验 · 留一中心验证','按中心完整留出测试集。训练、调参和阈值选择仅使用其余中心，核对患者不重叠。','逐中心结果、汇总方式与不确定性区间','待确认数据范围，尚未执行。'],
 ['C','分层校准 · 组间比较','固定相同分箱规则，按患者重采样并比较各亚组校准差异。','分层校准误差与差异区间','已有分层图，尚缺差异区间。']
];
const skillCatalog=[
 ['博士论文统稿','dissertation-synthesis','梳理总问题、贡献与章节关系，检查跨章证据和答辩风险。','papers:博士论文','GraduationCap'],
 ['会议论文投稿','conference-paper','按具体会议与年度管理实验、写作、匿名检查和逐条回复。','papers:会议论文','FileText'],
 ['跨论文经验总结','cross-paper-lessons','从修订历史或外部范文提炼有边界、可复核的经验。','lessons','Layers'],
 ['文献调研与选题','idea-literature-mining','结合研究需求与技术证据寻找空白，保留反例。','library','BookOpen'],
 ['期刊投稿与返修','journal-paper','核对文章类型、会议稿新增贡献、投稿信和各轮返修依据。','papers:期刊论文','FileText']
];
const extSkills=[['CCFA-Skills','写作、实验、审稿与回复 · 按任务选择','https://github.com/mikubaka88/CCFA-Skills'],['P-Accept','投稿前同行比较 · 单独选择资料和评估器','https://github.com/mikutyan4/P-Accept']];
