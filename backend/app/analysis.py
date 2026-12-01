from collections import Counter, defaultdict
import re

STOP = set("the and for with from this that have there water supply complaint please मेरा हमारी है और को की का में से नहीं बहुत पर".split())

def insights(rows):
    groups = defaultdict(list)
    for c in rows:
        groups[(c.district, c.department, c.category)].append(c)
    result = []
    for (district, dept, category), items in groups.items():
        if len(items) < 2 and not any(x.repeat for x in items):
            continue
        words = Counter(w.lower() for x in items for w in re.findall(r"[\w\u0900-\u097f]+", x.text) if len(w) > 3 and w.lower() not in STOP)
        result.append({"district": district, "department": dept, "category": category,
            "count": len(items), "repeat_count": sum(x.repeat for x in items),
            "keywords": [w for w, _ in words.most_common(4)],
            "possible_causes": ["Service scheduling or capacity issue", "Local infrastructure maintenance backlog"],
            "confidence_note": "Pattern detected in synthetic complaint records; possible causes are hypotheses requiring field verification."})
    return sorted(result, key=lambda x: (x["repeat_count"], x["count"]), reverse=True)
