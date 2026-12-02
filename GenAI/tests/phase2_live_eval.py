"""Manual, quota-conscious live evaluation: run one batch per minute."""
import argparse
import datetime
import json
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

BASE = "https://insightstream-backend-phase2.onrender.com"
CASES = Path(__file__).parent / "fixtures" / "phase2_live_eval.json"

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--batch",type=int,choices=range(1,5),required=True)
    args=parser.parse_args()
    cases=json.loads(CASES.read_text(encoding="utf-8"))["cases"][(args.batch-1)*5:args.batch*5]
    rows=[]
    for case in cases:
        start=perf_counter()
        try:
            with urlopen(BASE+"/ask?"+urlencode({"query":case["query"]}),timeout=60) as response:
                result=json.load(response)
                rows.append({"case":case,"http_status":response.status,
                             "elapsed_ms":round((perf_counter()-start)*1000,1),"result":result})
        except HTTPError as exc:
            rows.append({"case":case,"http_status":exc.code,"elapsed_ms":round((perf_counter()-start)*1000,1)})
            if exc.code in (429,503):
                break
        except (URLError, TimeoutError, ValueError) as exc:
            rows.append({"case":case,"error":type(exc).__name__})
            break
        print(case["id"],rows[-1].get("http_status"),rows[-1].get("result",{}).get("quality"))
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path=Path(f"phase2_live_eval_batch{args.batch}_{stamp}.json")
    path.write_text(json.dumps({"batch":args.batch,"cases":rows,"note":"Human review required: exact factual correctness, relevance, citation support and abstention. No automatic accuracy claim."},ensure_ascii=False,indent=2),encoding="utf-8")
    print(path)

if __name__=="__main__":
    main()
