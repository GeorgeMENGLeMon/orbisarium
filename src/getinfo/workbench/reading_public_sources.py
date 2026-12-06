"""The exact originals approved for the isolated December 5 public Reader."""
from .publisher_hero import ARTICLE_URL

AZURE = "https://azure.microsoft.com/en-us/blog/"
PUBLISHERS = {"openai": "OpenAI Developers", "azure": "Microsoft Azure Blog",
              "azure-latest": "Microsoft Azure Blog", "mit": "MIT News", "paper": "arXiv"}
URLS = {
    "openai": ARTICLE_URL,
    "azure": AZURE + "azure-cobalt-200-vms-now-available-proven-on-real-workloads-and-built-for-the-agentic-era/",
    "azure-latest": AZURE + "from-sovereign-datacenters-to-the-factory-floor-azure-on-your-terms-at-microsoft-ignite-2026/",
    "mit": "https://news.mit.edu/2026/new-form-memory-helps-robots-learn-complex-skills-1201",
    "paper": "https://arxiv.org/html/2609.20820v3",
}

# Additive only: do not include these in URLS, consumed by the original preparation.
CHINESE_URLS = {
    "deepseek-v32-zh": "https://api-docs.deepseek.com/zh-cn/news/news251201/",
    "shlab-intern-s1-mini-zh": "https://www.shlab.org.cn/news/5444201",
}
