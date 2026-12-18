# 食谱与营养数据来源

- Guardian of Your Health 的定量餐食由本项目编写，食材克重列在每道食谱中。
- HowToCook 贡献者的中文食谱使用 The Unlicense。导入版本为 58c1b9af7900a9489c340bca39ef94a9a62314b1。菜谱保留原文链接，提取了食材和操作步骤。https://github.com/Anduin2017/HowToCook/blob/master/LICENSE
- Open Recipe Corpus 的结构化食谱使用 CC BY-SA 4.0。导入版本为 86102603bac07d79b94bc35cba5b50346798cc09。原作者署名、页面链接和修订信息保存在各条食谱中。安装包内的对应中文翻译和改编沿用 CC BY-SA 4.0。https://creativecommons.org/licenses/by-sa/4.0/
- 食材热量和蛋白质来自 USDA FoodData Central SR Legacy（2018-04），使用 CC0 1.0。每道可估算的食谱附对应食材记录。https://fdc.nal.usda.gov/download-datasets/
- 「本批中餐」的菜名和做法要点来自用户提供的两份清单，合并重名和确定的别名，另纳入用户提供的详细示例。新增家庭版做法包含参考用量、操作顺序和熟度判断；部分做法由本地 Qwen3-4B-Instruct-2507 拟稿。https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507
- 本批部分同名食谱采用 Jiayu Zheng 的「每日食光」（MIT），固定版本为 02a54789f23bad9790d5c66b8cc10916e084afa8。许可全文见同目录的 everyday-food-MIT.txt；未沿用其营养估算。https://github.com/Jiayu-zheng1/EveryDay_Food/tree/02a54789f23bad9790d5c66b8cc10916e084afa8
- 部分菜品参考公开研究语料中的食材事实，应用内的步骤为新写内容。https://counterfactual-recipe-generation.github.io/dataset_en.html
- 禽肉、鱼类和肉馅的熟度参考 FoodSafety.gov；河鲀条目引用广州市市场监督管理局食品安全消费提示。https://www.foodsafety.gov/food-safety-charts/safe-minimum-internal-temperatures https://scjgj.gz.gov.cn/ztzl/spaqxczl/content/post_10790719.html

营养估算按食材可食用量、来源中的单位换算和食谱份数计算。来源为按个描述且未指定大小时，适用食材使用数据库中的常见中等份量。适量的盐、水及少量香辛料不参与热量和蛋白质计算。主要原料无法匹配或换算时展示「营养数据待补充」。
