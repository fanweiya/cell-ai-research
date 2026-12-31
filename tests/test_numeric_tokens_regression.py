import unittest
from collections import Counter

import translation_quality


# 2026-12-09 从 papers.json 的 2612.11327v1 条目读取，原样保留作为真实回归样本。
WOOD_MICROSCOPY_SOURCE = (
    "Identifying species directly from timber helps verify species declarations in international trade and supports legitimate trade. "
    "Yet no dedicated foundation model has been publicly available for light micrographs of wood. "
    "Using Masked Siamese Networks (MSN) on approximately 100,000 micrographs, we pretrained a Vision Transformer (ViT-S/16) from scratch (MSN-W) and continued pretraining its ImageNet-pretrained counterpart (MSN-G) to obtain MSN-GW. "
    "With all encoders frozen, we compared representations from both models, five general-purpose ViT-S/16 vision foundation models (MoCo v3, MAE, iBOT, MSN-G, DINOv3), and larger encoders (ViT-B/16, ViT-L/16). "
    "On XDD_015 (Kyoto University's Xylarium Digital Database), Extreme Low-Shot linear probing used one transverse micrograph per reference tree to classify micrographs from held-out trees of the same taxa. "
    "With one reference tree per taxon (73 species-level taxa), MSN-GW achieved 42.26% Top-1 and 84.88% Top-5 Balanced Accuracy. "
    "Across sizes, MSN-G ViT-L/16 led general-purpose encoders on both metrics (39.92%, 77.14%). "
    "At each shot count (1, 2, 5), MSN-GW led all 20 encoder variants in mean Top-5 Balanced Accuracy. "
    "We designed a cross-magnification specimen retrieval task for ArchiWood's Anatomy collection (one correct match among 110 candidate specimens). "
    "Six ordered query-gallery magnification pairs (40x, 100x, 200x) per plane (transverse, radial, tangential) yielded 18 equally weighted configurations. "
    "MSN-W led all encoders (30.54% Top-1 Accuracy, 54.95% Top-5 Accuracy), exceeding the best general-purpose scores by 14.63 and 20.51 percentage points, respectively. "
    "These results suggest wood-specific pretraining benefits both downstream tasks. "
    "On Hugging Face, we release the first publicly available weights for vision backbones pretrained on light micrographs of wood via self-supervised learning. "
    "https://huggingface.co/mantis-ryuji/woodmicrossl"
)


# 2026-12-09 由项目现有翻译接口返回，原样保留作为真实回归样本。
WOOD_MICROSCOPY_TRANSLATED = (
    "直接从木材中鉴定树种，有助于核实国际贸易中的物种申报，从而支持合规贸易。然而，目前尚无专门针对木材光学显微图像的基础模型公开发布。"
    "本研究采用 Masked Siamese Networks（MSN），在约 100,000 张显微图像上从头预训练了一个 Vision Transformer（ViT-S/16），记为 MSN-W；同时对其 ImageNet 预训练版本进行持续预训练，得到 MSN-GW。"
    "在所有编码器参数冻结的条件下，我们对上述两个模型、五个通用 ViT-S/16 视觉基础模型（MoCo v3、MAE、iBOT、MSN-G、DINOv3）以及更大规模的编码器（ViT-B/16、ViT-L/16）的表征性能进行了比较。"
    "在 XDD_015 数据集（京都大学木材标本馆数字数据库）上，极少样本线性探针实验（Extreme Low-Shot linear probing）以每棵参考树一张横截面显微图像为条件，对来自相同分类单元中保留树木的显微图像进行分类。"
    "在每个分类单元仅一棵参考树的设置下（共 73 个种级分类单元），MSN-GW 实现了 42.26% 的 Top-1 均衡准确率和 84.88% 的 Top-5 均衡准确率。"
    "在各规模编码器中，MSN-G ViT-L/16 在两项指标上均领先于通用编码器（39.92%、77.14%）。"
    "在每个样本数量（1、2、5）下，MSN-GW 在全部 20 种编码器变体的平均 Top-5 均衡准确率中均排名第一。"
    "此外，我们针对 ArchiWood 解剖学图像集设计了一项跨放大倍数标本检索任务（110 个候选标本中含一个正确匹配）。"
    "按切面（横切、径切、弦切）分类，每个切面包含六对有序的查询-图库放大倍数组合（40×、100×、200×），共产生 18 个等权重配置。"
    "MSN-W 在所有编码器中表现最优，Top-1 准确率为 30.54%，Top-5 准确率为 54.95%，分别比最佳通用编码器高出 14.63 和 20.51 个百分点。"
    "上述结果表明，针对木材的专项预训练对两项下游任务均有裨益。我们已在 Hugging Face 上发布了首批公开可用的权重，这些权重来自以自监督学习方式在木材光学显微图像上预训练的视觉骨干网络。"
    "https://huggingface.co/mantis-ryuji/woodmicrossl"
)


# 2026-12-09 由项目翻译接口返回，并从 cron 修复记录原样固定。
DIMENSION_SEGMENTATION_SOURCE = (
    "Few-shot medical image segmentation aims to reduce annotation burden by conditioning predictions on a small number of annotated support examples. "
    "However, extending few-shot segmentation to 3D volumes remains challenging: existing 2D support-conditioned methods typically process query slices independently, limiting volumetric consistency, whereas propagation-based volumetric methods provide intra-volume propagation but often assume query-volume-specific initialization. "
    "In this work, we consider shared-support 3D few-shot segmentation, in which a single annotated 2D support slice is reused to segment multiple unseen 3D query volumes without requiring query-specific annotated context. "
    "Transferring target semantics from this shared external support to unseen query volumes requires robust cross-volume correspondence, while erroneous yet high-confidence query predictions may be amplified when reused as volumetric propagation anchors. "
    "To address these challenges, we propose S2Vol, a framework that decouples cross-volume semantic conditioning from verified intra-volume propagation. "
    "First, a lightweight in-context segmentation module built on a frozen SAM2 backbone transfers target semantics from the shared support slice to each query volume and produces candidate slice-level predictions. "
    "Second, a two-stage verification strategy combines model confidence with cross-slice semantic consensus to identify reliable query-derived anchors before volumetric propagation. "
    "Experiments across in-domain CT, cross-domain CT, and cross-modality evaluation on MR show that S2Vol improves mean Dice scores over the best competing methods by 5.26, 5.03, and 12.44 percentage points, respectively. "
    "These results demonstrate the effectiveness of shared-support semantic transfer and verification-guided propagation for annotation-efficient 3D medical image segmentation. "
    "Code will be released upon publication."
)

DIMENSION_SEGMENTATION_TRANSLATED = (
    "少样本医学图像分割旨在通过以少量已标注的支持样例为条件来引导预测，从而减轻标注负担。"
    "然而，将少样本分割扩展到三维体数据仍然具有挑战性：现有的二维支持条件化方法通常独立处理查询切片，限制了体数据内部的一致性；而基于传播的体数据方法虽能实现体内传播，却往往依赖针对特定查询体的初始化。"
    "本工作中，我们研究共享支持的三维少样本分割，即复用单张已标注的二维支持切片来分割多个未见过的三维查询体，且无需查询特异的标注上下文。"
    "将从这一共享外部支持迁移目标语义到未见查询体的过程，需要稳健的跨体对应关系；与此同时，错误但高置信度的查询预测一旦被复用为体数据传播的锚点，其误差可能被放大。"
    "为应对这些挑战，我们提出 S2Vol，该框架将跨体语义条件化与经校验的体内传播解耦。"
    "首先，一个构建在冻结 SAM2 主干之上的轻量级上下文内分割模块，将目标语义从共享支持切片迁移到每个查询体，并生成候选的切片级预测。"
    "其次，一种两阶段校验策略将模型置信度与跨切片语义一致性相结合，在体数据传播之前识别出可靠的、源自查询的锚点。"
    "在同域 CT、跨域 CT 以及 MR 上的跨模态评估中，S2Vol 的平均 Dice 分数分别比最优的对比方法提升了 5.26、5.03 和 12.44 个百分点。"
    "这些结果表明，共享支持的语义迁移与校验引导的传播对于标注高效的三维医学图像分割是有效的。代码将在论文发表时公开。"
)

MOSAIC_SOURCE = (
    "In medical imaging, foundation models (FMs) have emerged as powerful backbones for a wide range of downstream tasks.However, existing FMs are constrained by fixed input resolutions, fragmented task-specific knowledge, and the need for large-scale training corpora and substantial computational resources. "
    "To address these limitations, we propose multiteacher consolidation through self-supervised agglomerative distillation for computed tomography (MOSAIC), a resolution-flexible multi-teacher self-supervised distillation framework for CT representation learning that consolidates complementary knowledge from diverse medical imaging FMs. "
    "Specifically, MOSAIC integrates feature-level distillation from multiple expert teachers with an image-based joint-embedding predictive architecture (I-JEPA) objective, enabling the model to learn robust anatomical, semantic, and contextual representations from multi-resolution computed tomography (CT) slices by predicting masked target features. "
    "We evaluated MOSAIC across various clinically relevant validation benchmarks spanning visual question answering (VQA), classification, segmentation, image registration, and survival prediction. "
    "Across these tasks, MOSAIC consistently outperformed or matched its teachers, demonstrating the effectiveness of consolidating complementary FMs into a unified, resolution-flexible CT representation model utilizing ~1.5M 2D CT slices rather than massive-scale pretraining."
)

MOSAIC_TRANSLATED = (
    "在医学影像领域，基础模型（foundation models, FMs）已成为众多下游任务的强大骨干网络。然而，现有的基础模型受限于固定的输入分辨率、碎片化的任务专用知识，以及需要对大规模训练语料和大量计算资源的依赖。"
    "为解决这些局限，我们提出了 MOSAIC（multiteacher consolidation through self-supervised agglomerative distillation for computed tomography），一种面向 CT 表征学习的分辨率灵活多教师自监督蒸馏框架，能够从多种医学影像基础模型中整合互补知识。"
    "具体而言，MOSAIC 将来自多个专家教师模型的特征级蒸馏与基于图像的联合嵌入预测架构（I-JEPA）目标相结合，使模型能够通过预测被掩蔽的目标特征，从多分辨率计算机断层成像（CT）切片中学习稳健的解剖学、语义和上下文表征。"
    "我们在多个具有临床意义的验证基准上评估了 MOSAIC，涵盖视觉问答（VQA）、分类、分割、图像配准和生存预测。"
    "在这些任务中，MOSAIC 始终优于或持平其各教师模型，表明仅利用约 150 万张 2D CT 切片、而非超大规模预训练，即可将互补的基础模型整合为一个统一的、分辨率灵活的 CT 表征模型。"
)


# 2026-12-09 从维度变体复核记录读取，原样保留三组真实接口结果。
RETINAL_OCT_SOURCE = (
    r"There has been a tremendous amount of image processing and machine learning research to measure and classify disease progression from live optical coherence tomography (OCT) imaging of the retina. "
    r"The images considered here are large, complex, three-dimensional (3-D) and difficult to visualize effectively. "
    r"Many current supervised machine learning approaches, \emph{e.g.} neural networks, are non-metric meaning that any features or measurements generated can introduce systematic distortion that may be correlated with underlying non-meaningful physiological differences. "
    r"Here we present a metric learning approach using the normalized compression distance (NCD) combined with anisotropic structure-enhancing filters to quantify and visualize the principal differences among a collection of 3-D retinal images. "
    r"We validate the NCD-measured structural differences between pairs of images against the physician-measured change in visual field function, achieving a prediction error of $\sim$ 0.5 dB, more accurate than non-metric deep learning approaches. "
    r"The normalized compression vectors (NCV) are proposed as a feature set measuring visual differences among a collection of 3-D microscopy images. "
    r"The utility of the NCV for visualizing and measuring patterns of change is demonstrated for a human with moderate non-progressing glaucoma and for a non-human primate model using intraocular pressure setting manipulation. "
    r"We conclude with a brief simulation of non-metric embedding features, \emph{e.g.} from neural networks, introducing class-correlated statistical distortion."
)

RETINAL_OCT_TRANSLATED = (
    "已有大量图像处理与机器学习研究致力于从视网膜的活体光学相干断层扫描（OCT）成像中测量和分类疾病进展。"
    "本文所涉及的图像规模大、结构复杂、为三维（3-D）且难以有效可视化。"
    "当前许多监督式机器学习方法（如神经网络）是非度量的，这意味着其所生成的特征或测量可能引入系统性失真，并与不具有实际生理意义的潜在差异相关联。"
    "本文提出一种度量学习方法，将归一化压缩距离（NCD）与各向异性结构增强滤波器相结合，用于量化和可视化一组三维视网膜图像之间的主要差异。"
    "我们以医生测量的视野功能变化为参照，验证了图像对之间由NCD测量的结构差异，预测误差约为0.5 dB，优于非度量的深度学习方法。"
    "本文提出归一化压缩向量（NCV）作为特征集，用于测量一组三维显微图像之间的视觉差异。"
    "针对一名中度非进展性青光眼患者，以及一个通过眼压设定操控的非人灵长类动物模型，我们展示了NCV在可视化和测量变化模式方面的实用性。"
    "最后，我们通过简要模拟非度量嵌入特征（例如来自神经网络的特征）引入与类别相关的统计失真。"
)

PALYNOMORPH_SOURCE = (
    "Palynomorphs (microscopic, organic-walled fossils such as pollen, spores, and dinoflagellates) are important high-resolution records of past climates and are critical to the study of ancient ecosystems. "
    "Existing methods rely on manual analysis of high-resolution, multifocal digital microscopy images, which is slow and time-consuming and requires researchers to compromise on the scale of their investigations. "
    "To the best of our knowledge, our work proposes the first ever scalable end-to-end pipeline for automated palynomorph detection in whole slide images that addresses this bottleneck through: (1) efficient methods for decomposing and compressing digitized multifocal microscope slide images into tractable 2-dimensional tiles for analysis; (2) benchmarking modern object detection models, including RF-DETR, for the detection of palynomorphs, achieving an AP@50 of 0.879; (3) an efficient algorithm for the synthesis of detection outputs across large-scale, high-resolution images; and (4) an I/O optimization resulting in faster inference time. "
    "Our methods drastically reduce the time required for palynomorph detection in a single slide from often days of manual inspection to under one hour of automated analysis, enabling palynological research at a substantially greater scale."
)

PALYNOMORPH_TRANSLATED = (
    "孢粉体（palynomorphs，即具有有机壁的微体化石，如花粉、孢子和甲藻）是过去气候的高分辨率重要记录，对古生态系统研究至关重要。"
    "现有方法依赖于对高分辨率多焦点数字显微图像的人工分析，这一过程缓慢且耗时，迫使研究人员在研究规模上做出妥协。"
    "据我们所知，本研究提出了首个可扩展的端到端自动化全切片图像孢粉体检测流程，通过以下途径解决了这一瓶颈：（1）采用高效方法将数字化的多焦点显微切片图像分解并压缩为易于处理的二维图块以供分析；（2）对包括 RF-DETR 在内的现代目标检测模型进行基准测试，用于孢粉体检测，实现了 0.879 的 AP@50；（3）提出一种高效算法，用于在大尺度高分辨率图像中合成检测结果；（4）实施 I/O 优化以加快推理速度。"
    "我们的方法将单张切片孢粉体检测所需的时间从通常数天的人工检查大幅缩短至一小时以内的自动化分析，从而支持在更大规模上开展孢粉学研究。"
)

CRYO_EM_SOURCE = (
    "In single-particle cryo-electron microscopy (cryo-EM), high-resolution three-dimensional (3-D) refinement requires a reliable ab-initio model to converge to the correct structure. "
    "Both refinement and existing ab-initio methods estimate the orientations of the particle images together with the 3-D structure, which can be slow for large and noisy datasets. "
    "We present a method of moments approach that bypasses orientation estimation and recovers a 3-D ab-initio model from the first three moments of denoised images. "
    "On experimental datasets, our method produces ab-initio models rapidly and successfully initializes high-resolution refinement. "
    "This is the first successful application of method-of-moments-based ab-initio modeling to experimental datasets without assuming a uniform distribution of orientations."
)

CRYO_EM_TRANSLATED = (
    "在单颗粒冷冻电子显微术（cryo-EM）中，高分辨率三维（3-D）精修需要一个可靠的从头（ab-initio）模型，才能收敛到正确的结构。"
    "精修和现有的从头方法都会在估计 3-D 结构的同时估计颗粒图像的取向，这一过程在大规模且噪声较大的数据集上可能很慢。"
    "我们提出了一种矩方法（method of moments），它绕过取向估计，并从去噪图像的前三阶矩中恢复出一个 3-D 从头模型。"
    "在实验数据集上，我们的方法能够快速生成从头模型，并成功初始化高分辨率精修。"
    "这是基于矩方法的从头建模在不假设取向服从均匀分布的情况下首次成功应用于实验数据集。"
)


REAL_SOURCE = (
    "Background. Verbalized confidence from a hosted medical vision-language model is usually treated as packaging around an unchanged prediction. "
    "Methods. We held a nine-class colorectal histopathology prompt fixed except for the requested response format and evaluated MedGemma-27b-it on 10,004 validation and 7,180 external-center PathMNIST patches, with preregistered endpoints, randomized ties, and random floors recomputed for each patch set. "
    "Results. Requesting probabilities over all nine classes instead of a ranked top-3 reduced accuracy by 14.8 points on validation, -0.1475 [-0.1594, -0.1353], and 13.4 at the external center, -0.1341 [-0.1484, -0.1196], against chance accuracy of 0.1111. "
    "The nine-class prompt uniquely forbade commentary, reasoning, and a chosen answer; removing that prohibition at matched cardinality and token budget recovered +0.1878 [+0.1623, +0.2134] and +0.1911 [+0.1648, +0.2181], while changing cardinality with the prohibition absent moved accuracy by -0.0013 [-0.0300, +0.0280] and -0.0214 [-0.0494, +0.0071]. "
    "The nine-class format returned no parseable distribution on 7.6 and 7.7 percent of patches, mostly zero vectors in the two least-textured classes, and deferring these failures first explained its measurable selective-prediction gain. "
    "Across four vision-capable models, accuracy did not grade the cost: two models matched on accuracy differed five- to sevenfold. "
    "First-token logit entropy routed better than any elicited signal, +0.1820 [+0.1722, +0.1974] versus +0.0493 [+0.0377, +0.0649] relative to each signal's random floor. "
    "Conclusions. Response format changes a medical vision-language classifier, and the operative component here was the instruction suppressing an answer. "
    "Use logits when available; otherwise request a short ranked list without prohibiting reasoning or a chosen answer."
)

REAL_TRANSLATED = (
    "背景。对于托管部署的医学视觉-语言模型，其以文字表述的置信度通常被视为一层包装，包裹着并未改变的预测结果。"
    "方法。我们固定一个九分类结直肠组织病理学提示词，仅改变所要求的回答格式，并在 10,004 张验证集 PathMNIST 图块和 7,180 张外部中心 PathMNIST 图块上评估 MedGemma-27b-it；采用预注册的终点指标，对并列情况随机化处理，并针对每个图块集重新计算随机基线。"
    "结果。要求输出全部九个类别的概率、而非排序后的前三类（top-3），使验证集准确率下降 14.8 个百分点，为 -0.1475 [-0.1594, -0.1353]；在外部中心下降 13.4 个百分点，为 -0.1341 [-0.1484, -0.1196]；而随机猜测的准确率为 0.1111。"
    "九类别提示词独有之处在于禁止评论、推理以及给出选定答案。在输出类别数与 token 预算相匹配的条件下取消该禁令，准确率回升 +0.1878 [+0.1623, +0.2134] 和 +0.1911 [+0.1648, +0.2181]；而在不存在该禁令的情况下改变输出类别数，准确率变化仅为 -0.0013 [-0.0300, +0.0280] 和 -0.0214 [-0.0494, +0.0071]。"
    "九类别格式在 7.6% 和 7.7% 的图块上未返回可解析的概率分布，这些失败大多是纹理最少的两个类别上的零向量；只有在先对这些失败样本作拒判处理后，才能解释其可测得的选择性预测增益。"
    "在四个具备视觉能力的模型中，准确率并不能区分成本高低：两个准确率相当的模型，成本相差五到七倍。"
    "首 token 的 logit 熵在路由分流上优于任何经提问诱导得到的信号，相对于各信号自身的随机基线分别为 +0.1820 [+0.1722, +0.1974] 与 +0.0493 [+0.0377, +0.0649]。"
    "结论。回答格式会改变医学视觉-语言分类器的表现，本研究中真正起作用的成分是那条抑制给出答案的指令。"
    "在可获取 logits 时应使用 logits；否则应要求模型给出简短的排序列表，且不要禁止推理或给出选定答案。"
)


class NumericTokenRegressionTests(unittest.TestCase):
    def test_percent_spellings_match_symbol(self):
        expected = Counter({"percent:7.6": 1})
        for text in ("7.6 percent", "7.6 per cent", "7.6%", "7.6％"):
            with self.subTest(text=text):
                self.assertEqual(translation_quality._numeric_tokens(text), expected)

    def test_shared_percent_unit_marks_and_or_enumerations(self):
        expected = Counter({"percent:7.6": 1, "percent:7.7": 1})
        for text in ("7.6 and 7.7 percent", "7.6 or 7.7 per cent"):
            with self.subTest(text=text):
                self.assertEqual(translation_quality._numeric_tokens(text), expected)

    def test_shared_unit_does_not_absorb_independent_number(self):
        self.assertEqual(
            translation_quality._numeric_tokens(
                "10 samples and measurements of 7.6 and 7.7 percent"
            ),
            Counter({"number:10": 1, "percent:7.6": 1, "percent:7.7": 1}),
        )

    def test_grouped_and_ungrouped_thousands_match(self):
        grouped = translation_quality._numeric_tokens("10,004 validation and 7,180 test patches")
        ungrouped = translation_quality._numeric_tokens("10004 validation and 7180 test patches")
        self.assertEqual(grouped, ungrouped)
        self.assertEqual(grouped, Counter({"number:10004": 1, "number:7180": 1}))

    def test_map_threshold_does_not_inherit_the_next_percentage(self):
        source = "SpikeDet achieves 68.3% mAP@50 and 51.9% mAP@50:95."
        translated = "在目标检测基准上，SpikeDet 的 mAP@50 为 68.3%，mAP@50:95 为 51.9%。"
        expected = Counter({
            "percent:68.3": 1, "percent:51.9": 1, "number:50": 2, "number:95": 1,
        })
        self.assertEqual(translation_quality._numeric_tokens(source), expected)
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertTrue(valid, reason)
        valid, reason = translation_quality._translation_quality(
            source, translated.replace("51.9%", "52.0%")
        )
        self.assertFalse(valid)
        self.assertIn("percent:51.9", reason)

    def test_range_threshold_does_not_inherit_the_next_percentage(self):
        self.assertEqual(
            translation_quality._numeric_tokens("68.3% mAP@50:95 and 51.9% recall"),
            Counter({"percent:68.3": 1, "number:50": 1, "number:95": 1, "percent:51.9": 1}),
        )

    def test_real_probe_translation_passes(self):
        valid, reason = translation_quality._translation_quality(REAL_SOURCE, REAL_TRANSLATED)
        self.assertTrue(valid, reason)

    def test_real_probe_missing_value_fails(self):
        translated = REAL_TRANSLATED.replace("在 7.6% 和 7.7% 的图块", "在 7.6% 的图块")
        valid, reason = translation_quality._translation_quality(REAL_SOURCE, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.7", reason)

    def test_real_probe_changed_value_fails(self):
        translated = REAL_TRANSLATED.replace("7.7% 的图块", "7.8% 的图块")
        valid, reason = translation_quality._translation_quality(REAL_SOURCE, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.7", reason)

    def test_shared_percent_unit_omission_fails(self):
        source = "Failures occurred on 7.6 and 7.7 percent of patches."
        translated = "失败分别发生在 7.6 和 7.7 个图块样本中，记录完整。"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertFalse(valid)
        self.assertIn("percent:7.6", reason)

    def test_multiplier_and_repeated_values_remain_strict(self):
        self.assertEqual(
            translation_quality._numeric_tokens("2 million cells and 2 million nuclei"),
            Counter({"number:2000000": 2}),
        )
        source = "2 million cells and 2 million nuclei"
        translated = "共检测 200 万个细胞，并记录了细胞核数量。"
        valid, reason = translation_quality._translation_quality(source, translated)
        self.assertFalse(valid)
        self.assertIn("number:2000000", reason)


class DimensionTranslationRegressionTests(unittest.TestCase):
    def test_dimension_aliases_and_boundaries(self):
        aliases = {
            "2D": "dimension:2",
            "2d": "dimension:2",
            "2-D": "dimension:2",
            "2‑D": "dimension:2",
            "2-dimensional": "dimension:2",
            "2–dimensional": "dimension:2",
            "二维": "dimension:2",
            "two-dimensional": "dimension:2",
            "TWO-DIMENSIONAL": "dimension:2",
            "3D": "dimension:3",
            "3d": "dimension:3",
            "3-D": "dimension:3",
            "3—D": "dimension:3",
            "3-dimensional": "dimension:3",
            "3‑dimensional": "dimension:3",
            "三维": "dimension:3",
            "three-dimensional": "dimension:3",
            "THREE-DIMENSIONAL": "dimension:3",
        }
        for text, token in aliases.items():
            with self.subTest(text=text):
                self.assertEqual(translation_quality._numeric_tokens(text), Counter({token: 1}))
        embedded = translation_quality._numeric_tokens("S2Vol SAM2 x3D 2DModel")
        self.assertNotIn("dimension:2", embedded)
        self.assertNotIn("dimension:3", embedded)

    def test_parenthetical_aliases_count_once_and_repetitions_remain(self):
        self.assertEqual(
            translation_quality._numeric_tokens(
                "3D（三维）；二维（2D）；three-dimensional (3D); "
                "2D (two-dimensional)"
            ),
            Counter({"dimension:3": 2, "dimension:2": 2}),
        )
        self.assertEqual(
            translation_quality._numeric_tokens("3D imaging and 3D reconstruction"),
            Counter({"dimension:3": 2}),
        )
        self.assertEqual(
            translation_quality._numeric_tokens(
                "three-dimensional (3-D); 3-D（三维）; "
                "2-dimensional（2D）; 二维 (2-D)"
            ),
            Counter({"dimension:3": 2, "dimension:2": 2}),
        )
        self.assertEqual(
            translation_quality._numeric_tokens("3-D imaging and 3-D reconstruction"),
            Counter({"dimension:3": 2}),
        )

    def test_real_dimension_translation_passes(self):
        expected = Counter({
            "dimension:3": 4,
            "dimension:2": 2,
            "number:5.26": 1,
            "number:5.03": 1,
            "number:12.44": 1,
        })
        self.assertEqual(
            translation_quality._numeric_tokens(DIMENSION_SEGMENTATION_SOURCE),
            expected,
        )
        self.assertEqual(
            translation_quality._numeric_tokens(DIMENSION_SEGMENTATION_TRANSLATED),
            expected,
        )
        valid, reason = translation_quality._translation_quality(
            DIMENSION_SEGMENTATION_SOURCE,
            DIMENSION_SEGMENTATION_TRANSLATED,
        )
        self.assertTrue(valid, reason)

    def test_real_mosaic_translation_passes(self):
        expected = Counter({"number:1500000": 1, "dimension:2": 1})
        self.assertEqual(translation_quality._numeric_tokens(MOSAIC_SOURCE), expected)
        self.assertEqual(translation_quality._numeric_tokens(MOSAIC_TRANSLATED), expected)
        valid, reason = translation_quality._translation_quality(
            MOSAIC_SOURCE,
            MOSAIC_TRANSLATED,
        )
        self.assertTrue(valid, reason)

    def test_real_retinal_oct_translation_passes(self):
        expected = Counter({"dimension:3": 3, "number:0.5": 1})
        self.assertEqual(translation_quality._numeric_tokens(RETINAL_OCT_SOURCE), expected)
        self.assertEqual(
            translation_quality._numeric_tokens(RETINAL_OCT_TRANSLATED), expected
        )
        valid, reason = translation_quality._translation_quality(
            RETINAL_OCT_SOURCE,
            RETINAL_OCT_TRANSLATED,
        )
        self.assertTrue(valid, reason)

    def test_real_palynomorph_translation_passes(self):
        expected = Counter({
            "dimension:2": 1,
            "number:1": 1,
            "number:2": 1,
            "number:50": 1,
            "number:0.879": 1,
            "number:3": 1,
            "number:4": 1,
        })
        self.assertEqual(translation_quality._numeric_tokens(PALYNOMORPH_SOURCE), expected)
        self.assertEqual(
            translation_quality._numeric_tokens(PALYNOMORPH_TRANSLATED), expected
        )
        valid, reason = translation_quality._translation_quality(
            PALYNOMORPH_SOURCE,
            PALYNOMORPH_TRANSLATED,
        )
        self.assertTrue(valid, reason)

    def test_real_cryo_em_translation_passes(self):
        expected = Counter({"dimension:3": 3})
        self.assertEqual(translation_quality._numeric_tokens(CRYO_EM_SOURCE), expected)
        self.assertEqual(translation_quality._numeric_tokens(CRYO_EM_TRANSLATED), expected)
        valid, reason = translation_quality._translation_quality(
            CRYO_EM_SOURCE,
            CRYO_EM_TRANSLATED,
        )
        self.assertTrue(valid, reason)

    def test_palynomorph_missing_enumeration_number_fails(self):
        translated = PALYNOMORPH_TRANSLATED.replace("（2）", "", 1)
        valid, reason = translation_quality._translation_quality(
            PALYNOMORPH_SOURCE,
            translated,
        )
        self.assertFalse(valid)
        self.assertIn("number:2", reason)

    def test_changed_dimension_fails(self):
        translated = DIMENSION_SEGMENTATION_TRANSLATED.replace(
            "三维体数据", "二维体数据", 1
        )
        valid, reason = translation_quality._translation_quality(
            DIMENSION_SEGMENTATION_SOURCE,
            translated,
        )
        self.assertFalse(valid)
        self.assertIn("dimension:3", reason)

    def test_missing_dimension_mention_fails(self):
        translated = DIMENSION_SEGMENTATION_TRANSLATED.replace(
            "三维医学图像分割", "医学图像分割", 1
        )
        valid, reason = translation_quality._translation_quality(
            DIMENSION_SEGMENTATION_SOURCE,
            translated,
        )
        self.assertFalse(valid)
        self.assertIn("dimension:3", reason)

    def test_changed_experimental_value_fails(self):
        translated = DIMENSION_SEGMENTATION_TRANSLATED.replace("5.26", "5.27", 1)
        valid, reason = translation_quality._translation_quality(
            DIMENSION_SEGMENTATION_SOURCE,
            translated,
        )
        self.assertFalse(valid)
        self.assertIn("number:5.26", reason)


class WoodMicroscopyTranslationRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WOOD_MICROSCOPY_SOURCE

    def test_top_rank_identifier_is_not_shared_percentage(self):
        source_excerpt = "42.26% Top-1 and 84.88% Top-5 Balanced Accuracy"
        self.assertEqual(
            translation_quality._numeric_tokens(source_excerpt),
            Counter({
                "percent:42.26": 1,
                "number:1": 1,
                "percent:84.88": 1,
                "number:5": 1,
            }),
        )

    def test_real_interface_translation_passes(self):
        valid, reason = translation_quality._translation_quality(
            self.source, WOOD_MICROSCOPY_TRANSLATED
        )
        self.assertTrue(valid, reason)

    def test_real_interface_translation_missing_number_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "110 个候选标本", "候选标本"
        )
        valid, reason = translation_quality._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("number:110", reason)

    def test_real_interface_translation_changed_number_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "73 个种级分类单元", "74 个种级分类单元"
        )
        valid, reason = translation_quality._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("number:73", reason)

    def test_real_interface_translation_missing_percent_unit_fails(self):
        translated = WOOD_MICROSCOPY_TRANSLATED.replace(
            "42.26% 的 Top-1", "42.26 的 Top-1"
        )
        valid, reason = translation_quality._translation_quality(self.source, translated)
        self.assertFalse(valid)
        self.assertIn("percent:42.26", reason)


if __name__ == "__main__":
    unittest.main()
