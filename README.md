# Wikibooks 食材搭配挖掘与推荐

给定一道菜的部分食材，能否从其他食谱中推测出缺少的那一种？本项目用 PySpark RDD 统计食材共现，生成有向关联规则，再与直接推荐高频食材的方法比较。仓库包含清洗后的数据和纯 Python 对照实现，无需访问网站或部署 Hadoop 即可复算指标。

## 实验结果

从英文 Wikibooks Cookbook 的 10 个类别尝试采集 523 个页面，保留 514 份食谱，共 1,289 种规范化食材。按食谱标题族或相同食材集合分组，减少相似食谱跨训练集与测试集的情况。固定种子 `20261127`，训练集 411 份，测试集 103 份。每份测试食谱隐藏一种食材，前五个候选中包含它即算命中。

| 方法 | 命中数 | Hit@5 |
| --- | ---: | ---: |
| 训练集热门食材 | 23 / 103 | 22.3% |
| 关联规则，不足五项时用热门食材补齐 | 28 / 103 | 27.2% |

本次划分中，规则方法多命中 5 份食谱。补齐前有 95.1% 的测试食谱能产生至少一个规则候选，但 23.3% 的隐藏食材在训练集中从未出现。覆盖率不等于命中率。这是单次划分、单机伪分布式实验，不是多机性能测试。

![串行复核的 Top-5 命中率](docs/hit_rate.png)

## 本地复现

在仓库根目录运行（已用 Python 3.10 验证）。测试和串行计算只用标准库。重复运行时请换一个不存在的输出目录。

```bash
python -m unittest discover -s tests -v
python reference_check.py --input data/full_recipes.jsonl --output work/reference --mode full
python package_dataset.py --input data --output work/dataset.zip --mode full
```

`work/reference/` 下的 `summary.jsonl`、`rules.jsonl` 和 `predictions.jsonl` 分别记录指标、规则和每份食谱的预测。打包脚本核对数据摘要、记录结构与计数，只打包规范化数据、统计和来源说明。可选绘图：

```bash
python -m pip install "Pillow>=10.1"
python visualize.py --results work/reference --out work/charts
```

## 从食谱到推荐

1. `crawl.py` 解析食材段落，`common.py` 处理数量、同义词和重复项，排除可选或含义不明确的条目。每条记录保留原页面链接。
2. `spark_rules.py` 统计训练集单项频次和食材对共现次数。对于 A → B，支持度是同时出现的比例，置信度是含 A 的食谱中也含 B 的比例，提升度是置信度除以 B 的总体出现比例。
3. 保留共现次数至少 5、提升度至少 1.2 的 400 条有向规则。过滤已知食材，对同一候选只保留最优规则，依次按置信度、提升度和共现次数降序排列。

![串行复核的食材搭配示例](docs/pairing.png)

## Spark on YARN 复现

原实验使用 Linux 单机、Java 8、Hadoop 2.8.5（`/usr/local/hadoop`）、Spark 2.4.7（`/usr/local/spark`）及与该版本 PySpark 兼容的 `/usr/bin/python3`。本地串行环境不等同于旧版 Spark 环境。脚本针对主机名 `master`、用户 `hadoop` 的隔离实验机，依赖 Bash、ss、timeout 和 nohup。

**仅在全新的实验环境执行第一条命令。** 它会在 `~/cookbook-pseudo` 创建配置、格式化新建的空 NameNode 目录、启动服务并运行 WordCount。已有该环境时不要重复初始化；确认服务运行后只执行第二条。不要在生产集群执行。

```bash
bash scripts/run_pseudo_wordcount.sh
bash scripts/run_pseudo_spark.sh
```

HDFS 使用 `hdfs://127.0.0.1:19000`，YARN ResourceManager 使用 `127.0.0.1:19403`。提交脚本会校验数据、运行 `spark_smoke.py`、上传到 HDFS 并以 4 个分区运行正式作业。成功标记为 `SPARK_YARN_OK`，本地结果目录由 `Evidence:` 指示。仓库图表来自串行复核，不是集群日志。

## 重新采集（可选）

复现实验建议使用仓库快照。若需更新，先检查网站访问规则，在 Bash 中设置 `CONTACT` 为自己的有效 `mailto:` 地址或 HTTPS 联系页，执行 `python crawl.py --mode pilot --out work/crawl --contact "$CONTACT"`。人工检查至少 10 条样本，在 `work/crawl/pilot_review.json` 的 `checks` 数组记录逐项检查结果，审核通过后才设置 `approved` 为 `true`。再把命令中的 `pilot` 改为 `full`。网页会变化，重新采集的结果可能不同。

## 数据与代码授权

食谱来源、改动和原作者署名见 [数据来源说明](DATA_ATTRIBUTION.md) 及各记录的 `url`。数据的许可条件不适用于项目代码。代码目前公开供查阅，尚未指定开源许可证。
