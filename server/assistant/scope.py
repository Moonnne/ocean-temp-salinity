"""话题边界：只服务本平台的温盐数据，其余请求在调用模型前直接拦截。"""

import re

REFUSAL = ("我只负责本平台的海洋温盐数据，这个问题不在范围内。可以问我：平台有哪些数据集、"
           "某天某个经纬度和深度的温度或盐度、某个格点的历史与预报、不同预报来源的误差。")

# 与温盐数据无关的常见请求：编程、写作、翻译、其它领域知识。
OFF_TOPIC = re.compile("|".join([
    r"冒泡", r"排序算法", r"代码", r"编程", r"脚本", r"函数", r"正则", r"报错",
    r"调试", r"编译", r"爬虫", r"算法题", r"数据结构", r"翻译", r"作文", r"写诗", r"笑话",
    r"故事", r"歌词", r"文案", r"简历", r"邮件", r"论文", r"股票", r"基金", r"彩票", r"天气",
    r"气温", r"新闻", r"政治", r"法律", r"医疗", r"诊断", r"菜谱", r"做饭", r"旅游", r"酒店",
    r"电影", r"游戏", r"星座", r"减肥", r"健身",
    r"(?<![a-z0-9_])(?:python|java|javascript|typescript|c\+\+|html|css|sql|numpy|pandas|torch|git|docker|"
    r"linux|windows|excel|word|ppt|js|json|translate|poem|joke)(?![a-z0-9_])",
]), re.I)


def off_topic(message):
    return bool(OFF_TOPIC.search(message))
