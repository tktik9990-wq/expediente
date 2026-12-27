import json, os, time, requests

def api(query, variables=None):
    r = requests.post("https://api.buffer.com", timeout=60, json={"query":query,"variables":variables or {}},
                      headers={"Authorization": f"Bearer {os.environ['BUFFER_API_KEY']}"})
    d = r.json()
    if d.get("errors"): raise SystemExit(d["errors"])
    return d["data"]

meta = json.load(open("meta.json", encoding="utf-8"))
url = os.environ["BASE_URL"].rstrip("/") + "/" + meta["archivo"]
for _ in range(30):
    if requests.head(url, timeout=30).status_code == 200: break
    time.sleep(10)
else: raise SystemExit("El vídeo no está accesible: " + url)

org = api("query{account{organizations{id}}}")["account"]["organizations"][0]["id"]
canales = api("query($i:ChannelsInput!){channels(input:$i){id service}}", {"i":{"organizationId":org}})["channels"]
canal = next(c["id"] for c in canales if c["service"] == "tiktok")

res = api("""mutation($i:CreatePostInput!){createPost(input:$i){
  __typename ... on PostActionSuccess{post{id}} ... on MutationError{message}}}""", {"i":{
    "channelId":canal, "text":meta["descripcion"], "schedulingType":"automatic", "mode":"shareNow",
    "assets":[{"video":{"url":url}}], "metadata":{"tiktok":{"isAiGenerated":True}}}})["createPost"]
print(res)
if res["__typename"] != "PostActionSuccess": raise SystemExit(1)
