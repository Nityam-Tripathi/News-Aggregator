"""Match topics in headlines and descriptions, including previously stored articles."""
import re

TOPICS = {
    "AI": r"AI|artificial intelligence|generative AI|machine learning|LLMs?|large language models?",
    "OpenAI": r"OpenAI|ChatGPT",
    "Anthropic": r"Anthropic|Claude AI",
    "Semiconductors": r"semiconductors?|chipsets?|GPUs?|Nvidia",
    "Software": r"software|programming|operating systems?|open.source",
    "Cybersecurity": r"cybersecurity|ransomware|data breaches",
    "Hardware": r"hardware|laptops?|smartphones?|iPhones?|Android",
    "Cloud computing": r"cloud computing|cloud infrastructure|data cent(er|re)s?",
    "Robotics": r"robots?|robotics",
    "Technology": r"technology|technologies|tech",
}
TOPIC_PATTERN = "|".join(TOPICS.values())
MATCHERS = {label: re.compile(r"\b(" + pattern + r")\b", re.I)
            for label, pattern in TOPICS.items()}


def article_keywords(title, description):
    text = f"{title or ''} {description or ''}"
    return [label for label, matcher in MATCHERS.items() if matcher.search(text)]
