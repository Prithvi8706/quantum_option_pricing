import json, sys, collections
S, cr, step, model = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
r = json.load(open(f"{S}/{cr}/copy_redesign.json"))
L = r["leaves"]
src = json.load(open(f"{S}/{cr}/{step}/source.json"))
sc = json.load(open(f"{S}/{cr}/{step}/schedule_capped.json"))
calls = src["forward_calls"]
tot = collections.Counter(); per = []
for g in sc["groups"]:
    best = max(g["call_indices"], key=lambda i: L[calls[i]["leaf"]]["depth"][model])
    e = L[calls[best]["leaf"]]
    tot[e["op"]] += e["depth"][model]
    per.append((g["wave"], e["op"], e["depth"][model], len(g["call_indices"])))
print("forward sum", sum(tot.values()), dict(tot.most_common()))
print(per)
