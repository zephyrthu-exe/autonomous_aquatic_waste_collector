# Aquatic Waste Collection API

ဒီ Backend API သည် Autonomous Aquatic Waste Collection Project အတွက် တည်ဆောက်ထားသော Server Application ဖြစ်သည်။

ဒီစနစ်သည် Boat မှ ပေးပို့လာသော Image နှင့် Telemetry Data များကို လက်ခံသိမ်းဆည်းပြီး Boat အတွက် Command များ ပြန်လည်ပေးပို့နိုင်ရန် ရည်ရွယ်ထားသည်။

## 1. Project Overview

ဒီ Backend System ၏ အဓိကလုပ်ဆောင်ချက်များမှာ -

- Boat မှ Camera Image များကို လက်ခံခြင်း။
- GPS နှင့် Sensor Data များကို လက်ခံသိမ်းဆည်းခြင်း။
- Boat အတွက် Command များ ဖန်တီးပေးခြင်း။
- Command Lifecycle ကို စီမံခန့်ခွဲခြင်း။
- Heartbeat နှင့် Acknowledgement များကို စစ်ဆေးခြင်း။
- သိမ်းဆည်းထားသော Data များကို API မှတစ်ဆင့် ပြန်လည်ရယူနိုင်ခြင်း။

## 2. Technology Stack

ဒီ Backend ကို တည်ဆောက်ရာမှာ အောက်ပါ Technologies များကို အသုံးပြုထားသည်။

- Python — Programming Language
- FastAPI — Backend API Framework
- Uvicorn — ASGI Server
- Pydantic — Request Data Validation
- SQLite — Database

## 3. လိုအပ်ချက်များ (Requirements)



ဒီ Backend ကို လက်ရှိ Development နဲ့ စမ်းသပ်အတည်ပြုရာမှာ **Python 3.15** ကို အသုံးပြုထားပါတယ်။



Project အတွက် လိုအပ်တဲ့ Python Packages တွေကို Install လုပ်ရန် အောက်ပါ Command တွေကို အသုံးပြုပါ။



```powershell

python -m venv .venv

.\\.venv\\Scripts\\Activate.ps1

python -m pip install -r requirements.txt

```



Command တစ်ခုချင်းစီရဲ့ ရည်ရွယ်ချက်ကတော့—



- ပထမ Command က Python Virtual Environment အသစ်တည်ဆောက်ပေးပါတယ်။

- ဒုတိယ Command က Virtual Environment ကို Activate လုပ်ပေးပါတယ်။

- တတိယ Command က `requirements.txt` ထဲမှာ သတ်မှတ်ထားတဲ့ Packages တွေကို Install လုပ်ပေးပါတယ်။



## 4. Configuration (ပြင်ဆင်သတ်မှတ်ခြင်း)



ဒီ API က Device တွေရဲ့ Authentication အတွက် `DEVICE_TOKEN` ဆိုတဲ့ Environment Variable ကို အသုံးပြုပါတယ်။



Server မစတင်ခင် PowerShell မှာ ကိုယ်ပိုင် Development Token တစ်ခု သတ်မှတ်ပေးရပါမယ်။



```powershell

$env:DEVICE_TOKEN = "replace-with-your-own-random-token"

```



အဲဒီ Token ကို API အသုံးပြုခွင့်ရှိတဲ့ Device တွေက HTTP Request ပို့တဲ့အခါ `x-device-token` Header ထဲမှာ ထည့်ပေးရပါမယ်။



လက်ရှိ Source Code ထဲမှာ Development အတွက် Default Token တစ်ခု သတ်မှတ်ထားပါတယ်။ ဒါပေမဲ့ Production Environment (လက်တွေ့အသုံးပြုမယ့် Server) မှာ အဲဒီ Default Token ကို မသုံးသင့်ပါဘူး။



**မှတ်ချက်:** လက်ရှိ Application က Operating System ရဲ့ Environment Variables တွေကို တိုက်ရိုက်ဖတ်ယူတာဖြစ်ပါတယ်။ `.env` ဖိုင်ကို အလိုအလျောက်ဖတ်ယူနိုင်တဲ့ လုပ်ဆောင်ချက် မထည့်ရသေးပါဘူး။



## 5. Server စတင်ခြင်း (Start the Server)



`backend` Folder ထဲကို ရောက်နေတဲ့အချိန် အောက်ပါ Command ကို Run လုပ်ပါ။



```powershell

python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

```



Server အောင်မြင်စွာ စတင်သွားရင် အောက်ပါ URL တွေကနေ အသုံးပြုနိုင်ပါတယ်။



- **Local API:** http://127.0.0.1:8000

- **API Documentation:** http://127.0.0.1:8000/docs

- **OpenAPI Specification:** http://127.0.0.1:8000/openapi.json



Application စတင်တဲ့အချိန်မှာ SQLite Database ကို အလိုအလျောက် Initialize လုပ်ပေးပါတယ်။



Database ဖိုင်နဲ့ Upload လုပ်ထားတဲ့ Image ဖိုင်တွေကို `backend/storage/` Folder အောက်မှာ သိမ်းဆည်းပါတယ်။



## 6. API Endpoints



API ရဲ့ အခြေခံ Path ကတော့—



`/api/v1`



| Method | Endpoint | ရည်ရွယ်ချက် | Authentication |

|---|---|---|---|

| POST | `/images/{device_id}` | Boat က ပေးပို့တဲ့ JPEG Image ကို Upload လုပ်ခြင်း | Device Token လိုအပ် |

| GET | `/images` | သိမ်းဆည်းထားတဲ့ Image Records တွေ ရယူခြင်း | လက်ရှိ API မှာ မလိုအပ်သေး |

| POST | `/telemetry` | Sensor နဲ့ GPS Data တွေ ပေးပို့ခြင်း | Device Token လိုအပ် |

| GET | `/telemetry` | Telemetry History ရယူခြင်း | လက်ရှိ API မှာ မလိုအပ်သေး |

| POST | `/commands` | Boat အတွက် Command အသစ် ဖန်တီးခြင်း | Device Token လိုအပ် |

| GET | `/commands` | Command History ရယူခြင်း | Device Token လိုအပ် |

| GET | `/commands/next/{device_id}` | Boat အတွက် နောက်ထပ်လုပ်ဆောင်ရမယ့် Command ကို ရယူခြင်း | Device Token လိုအပ် |

| POST | `/commands/{command_id}/heartbeat` | လုပ်ဆောင်နေဆဲ Command ရဲ့ Lease သက်တမ်းတိုးခြင်း | Device Token နှင့် Claim Token လိုအပ် |

| POST | `/commands/{command_id}/ack` | Command လုပ်ဆောင်မှုရလဒ်ကို Backend ဆီ အသိပေးခြင်း | Device Token နှင့် Claim Token လိုအပ် |



ထပ်မံအသုံးပြုနိုင်တဲ့ Endpoint တွေကတော့—



- `GET /` — API ရဲ့ Root Endpoint ဖြစ်ပါတယ်။

- `GET /api/v1/health` — Backend Server အလုပ်လုပ်နေခြင်း ရှိ၊ မရှိ စစ်ဆေးဖို့ ဖြစ်ပါတယ်။



## 7. Authentication Headers (အထောက်အထားစစ်ဆေးခြင်း)



Device Authentication လိုအပ်တဲ့ API တွေကို Request ပို့တဲ့အခါ အောက်ပါ Header ကို ထည့်ပေးရပါမယ်။



```http

x-device-token: YOUR_DEVICE_TOKEN

```



Command Heartbeat နဲ့ Acknowledgement Endpoint တွေမှာတော့ အောက်ပါ Header ကိုပါ ထပ်ထည့်ပေးရပါမယ်။



```http

x-claim-token: YOUR_CLAIM_TOKEN

```



**လုံခြုံရေးသတိပြုရန်**



Device Token နဲ့ Claim Token နှစ်မျိုးလုံးကို လျှို့ဝှက်ထားရပါမယ်။



Token အစစ်တွေကို Source Code, Screenshot, Log ဖိုင်နဲ့ Public GitHub Repository တွေထဲမှာ မထည့်သွင်းသင့်ပါဘူး။



## 8. Image Upload (ဓာတ်ပုံပေးပို့ခြင်း)



Endpoint:



```http

POST /api/v1/images/{device_id}

```



လိုအပ်တဲ့ Headers တွေကတော့—



```http

x-device-token: YOUR_DEVICE_TOKEN

Content-Type: image/jpeg

x-image-id: optional-client-image-id

```



ဒီ API ကို အသုံးပြုတဲ့အခါ JPEG Image ရဲ့ Binary Data ကို Request Body အနေနဲ့ တိုက်ရိုက်ပေးပို့ရပါမယ်။



လက်ရှိ Image Upload API မှာ အောက်ပါ Validation Rules တွေ သတ်မှတ်ထားပါတယ်။



- JPEG Image အမျိုးအစားကိုသာ လက်ခံပါတယ်။

- Image ဖိုင်အရွယ်အစား အများဆုံး 2 MB အထိသာ လက်ခံပါတယ်။

- အသုံးပြုခွင့်ရှိတဲ့ Device Token ထည့်ပေးဖို့ လိုအပ်ပါတယ်။



## 9. Telemetry (GPS နှင့် Sensor Data ပေးပို့ခြင်း)



Endpoint:



```http

POST /api/v1/telemetry

```



လိုအပ်တဲ့ Headers:



```http

x-device-token: YOUR_DEVICE_TOKEN

Content-Type: application/json

```



Request Example:



```json

{

&#x20; "device_id": "boat-01",

&#x20; "sequence": 1,

&#x20; "timestamp": "2026-12-20T09:30:00+06:30",

&#x20; "gps": {

&#x20;   "latitude": 16.8661,

&#x20;   "longitude": 96.1951

&#x20; },

&#x20; "heading_deg": 90,

&#x20; "sensors": {

&#x20;   "temperature_c": 29.5,

&#x20;   "ph": 7.2,

&#x20;   "turbidity_ntu": 15.4

&#x20; },

&#x20; "battery_percentage": 85

}

```



**မဖြစ်မနေ ပါဝင်ရမယ့် Fields တွေ**



- `device_id` — Boat ရဲ့ သတ်မှတ်ထားတဲ့ ID။

- `sequence` — ပေးပို့လိုက်တဲ့ Data ရဲ့ အစဉ်နံပါတ်။

- `timestamp` — Data ပေးပို့တဲ့ အချိန်။

- `gps` — GPS တည်နေရာအချက်အလက်။



**Data Validation Rules**



| Field | သတ်မှတ်ချက် |

|---|---|

| device_id | အနည်းဆုံး 1 လုံးမှ အများဆုံး 40 လုံးအထိ။ အင်္ဂလိပ်အက္ခရာ၊ နံပါတ်၊ Underscore နှင့် Hyphen များသာ ခွင့်ပြုသည်။ |

| sequence | 0 သို့မဟုတ် 0 ထက်ကြီးသော Integer ဖြစ်ရမည်။ |

| latitude | -90 မှ 90 အတွင်း ဖြစ်ရမည်။ |

| longitude | -180 မှ 180 အတွင်း ဖြစ်ရမည်။ |

| heading_deg | 0 မှ 360 အောက်အထိ ဖြစ်ရမည်။ |

| ph | 0 မှ 14 အတွင်း ဖြစ်ရမည်။ |

| turbidity_ntu | 0 သို့မဟုတ် 0 ထက်ကြီးရမည်။ |

| battery_percentage | 0 မှ 100 အတွင်း ဖြစ်ရမည်။ |



`temperature_c`, `heading_deg`, Sensor Readings နဲ့ `battery_percentage` တို့ကို Schema သတ်မှတ်ချက်အရ မပေးပို့ထားခြင်း သို့မဟုတ် `null` ပေးပို့ခြင်း ပြုလုပ်နိုင်ပါတယ်။



Telemetry History ကို ပြန်လည်ရယူရန်—



```http

GET /api/v1/telemetry?limit=100

```



အသုံးပြုနိုင်ပါတယ်။



## 10. Boat Command System (Boat ကို အမိန့်ပေးခြင်း)



ဒီစနစ်က Backend ကနေ Boat ကို အမိန့်ပေးနိုင်ဖို့ အသုံးပြုပါတယ်။



Command အသစ်တစ်ခု ဖန်တီးရန်—



```http

POST /api/v1/commands

```



လိုအပ်တဲ့ Header:



```http

x-device-token: YOUR_DEVICE_TOKEN

Content-Type: application/json

```



Request Example:



```json

{

&#x20; "device_id": "boat-01",

&#x20; "command_type": "SEARCH",

&#x20; "parameters": {},

&#x20; "ttl_seconds": 30

}

```



**အသုံးပြုနိုင်တဲ့ Command အမျိုးအစားများ**



- `SEARCH` — အမှိုက်ရှာဖွေခြင်း။

- `APPROACH` — တွေ့ရှိထားတဲ့ အမှိုက်တည်နေရာဆီ ချဉ်းကပ်ခြင်း။

- `COLLECT` — အမှိုက်ကောက်ယူခြင်း။

- `RETURN` — သတ်မှတ်ထားတဲ့ ပြန်လာရာနေရာသို့ ပြန်လာခြင်း။

- `STOP` — လက်ရှိလုပ်ဆောင်ချက်ကို ရပ်တန့်ခြင်း။



`parameters` က အပိုဆောင်းအချက်အလက်တွေ ထည့်ပေးနိုင်တဲ့ JSON Object ဖြစ်ပါတယ်။



`ttl_seconds` က Command တစ်ခု အကျုံးဝင်နေမယ့် အချိန်ကို သတ်မှတ်ပေးတာဖြစ်ပါတယ်။ ထည့်မပေးထားရင် Default အနေနဲ့ 30 စက္ကန့် သတ်မှတ်ထားပါတယ်။



ခွင့်ပြုထားတဲ့ အချိန်က 1 စက္ကန့်မှ 300 စက္ကန့်အထိ ဖြစ်ပါတယ်။



### Command Lifecycle (Command တစ်ခု လုပ်ဆောင်သွားပုံ)



1\. ခွင့်ပြုထားတဲ့ Operator က Backend မှာ Command အသစ်တစ်ခု ဖန်တီးပါတယ်။

2\. Boat က `GET /api/v1/commands/next/{device_id}` ကို အခါအားလျော်စွာ Request ပို့ပြီး Command အသစ် ရှိ၊ မရှိ စစ်ဆေးပါတယ်။

3\. Backend က ရရှိနိုင်တဲ့ Command ကို Boat အတွက် Claim လုပ်ပေးပြီး `claim_token` ကို ပြန်ပေးပါတယ်။

4\. Boat က ရရှိလာတဲ့ Command ကို လုပ်ဆောင်ပါတယ်။

5\. Command လုပ်ဆောင်နေစဉ် Boat က Heartbeat ပေးပို့ပြီး Lease သက်တမ်းကို တိုးပေးရပါတယ်။

6\. Command ပြီးဆုံးသွားတဲ့အခါ Boat က Acknowledgement ပေးပို့ပြီး လုပ်ဆောင်မှုရလဒ်ကို Backend ဆီ အသိပေးပါတယ်။



### Heartbeat (Command လုပ်ဆောင်နေကြောင်း အသိပေးခြင်း)



Endpoint:



```http

POST /api/v1/commands/{command_id}/heartbeat

```



လိုအပ်တဲ့ Headers:



```http

x-device-token: YOUR_DEVICE_TOKEN

x-claim-token: YOUR_CLAIM_TOKEN

Content-Type: application/json

```



Request Body Example:



```json

{

&#x20; "device_id": "boat-01"

}

```



လက်ရှိ Backend မှာ Command တစ်ခုအတွက် Lease သက်တမ်းကို 15 စက္ကန့် သတ်မှတ်ထားပါတယ်။



Command ကို လုပ်ဆောင်နေတဲ့အချိန် Device က ပုံမှန် Heartbeat ပေးပို့ဖို့ လိုအပ်ပါတယ်။



လက်ရှိ Configuration အတွက် 5 စက္ကန့်တစ်ကြိမ် Heartbeat ပို့ဖို့ အကြံပြုထားပါတယ်။



Lease သက်တမ်း ကုန်သွားရင် နောက်ထပ် Device တစ်ခုက Command ကို ပြန်လည် Claim လုပ်နိုင်ပါတယ်။



အဲဒီလို ပြန်လည် Claim လုပ်တဲ့အခါ Backend က `claim_token` အသစ်တစ်ခု ထုတ်ပေးပါတယ်။ Token အဟောင်းကို ဆက်လက်အသုံးမပြုရပါဘူး။



### Command Acknowledgement (Command လုပ်ဆောင်မှု ပြီးဆုံးကြောင်း အသိပေးခြင်း)



Endpoint:



```http

POST /api/v1/commands/{command_id}/ack

```



လိုအပ်တဲ့ Headers:



```http

x-device-token: YOUR_DEVICE_TOKEN

x-claim-token: YOUR_CLAIM_TOKEN

Content-Type: application/json

```



**အောင်မြင်စွာ ပြီးဆုံးတဲ့အခါ ပေးပို့ရမယ့် Request Example**



```json

{

&#x20; "device_id": "boat-01",

&#x20; "status": "executed",

&#x20; "result_message": "Search operation completed"

}

```



**မအောင်မြင်တဲ့အခါ ပေးပို့ရမယ့် Request Example**



```json

{

&#x20; "device_id": "boat-01",

&#x20; "status": "failed",

&#x20; "result_message": "Motor operation failed"

}

```



`result_message` က မဖြစ်မနေ ထည့်စရာမလိုတဲ့ Field ဖြစ်ပါတယ်။ ထည့်သွင်းမယ်ဆိုရင် အများဆုံး စာလုံးရေ 500 အထိသာ ခွင့်ပြုပါတယ်။



## 11. Health Check (Server အလုပ်လုပ်ခြင်း ရှိ၊ မရှိ စစ်ဆေးခြင်း)



Request:



```http

GET /api/v1/health

```



အောင်မြင်တဲ့အခါ ရရှိနိုင်တဲ့ Response Example:



```json

{

&#x20; "status": "online"

}

```



ဒီ Endpoint ကို အသုံးပြုပြီး Backend Server အလုပ်လုပ်နေခြင်း ရှိ၊ မရှိ စစ်ဆေးနိုင်ပါတယ်။



## 12. Development အတွက် အရေးကြီးသော မှတ်ချက်များ



- လက်ရှိ Database အနေနဲ့ SQLite ကို အသုံးပြုထားပြီး Server စတင်တဲ့အခါ Database ကို Initialize လုပ်ပေးပါတယ်။

- Local Database ဖိုင်တွေနဲ့ Upload လုပ်ထားတဲ့ Image တွေကို Git Repository ထဲ မထည့်ထားပါဘူး။

- လက်ရှိ API က HTTP ကို အခြေခံပြီး Device တွေနဲ့ ဆက်သွယ်ပါတယ်။

- Python Virtual Boat Simulator ကို ဒီ Backend Delivery ထဲမှာ မထည့်သွင်းထားပါဘူး။

- လက်ရှိ Backend မှာ Frontend Dashboard နဲ့ Digital Twin Integration ကို အပြည့်အဝ မတည်ဆောက်ရသေးပါဘူး။

- ဒီ Server ကို Public Network ပေါ်မှာ အသုံးပြုမယ်ဆိုရင် Endpoint တွေရဲ့ Access Control နဲ့ Security ကို သေချာပြန်လည်စစ်ဆေးဖို့ လိုအပ်ပါတယ်။ လက်ရှိ API ရဲ့ OpenAPI Specification အရ Image နဲ့ Telemetry History ပြန်ယူတဲ့ GET Endpoints တွေမှာ Device Token မလိုအပ်သေးပါဘူး။

- OpenAPI Specification မှာ ဖော်ပြထားတဲ့ Response Codes တွေအပြင် Application အတွင်း သတ်မှတ်ထားတဲ့ အခြား Error Responses တွေလည်း ဖြစ်ပေါ်နိုင်ပါတယ်။



## 13. API Documentation (API အသုံးပြုပုံ လမ်းညွှန်)



Backend Server Run နေတဲ့အချိန် အောက်ပါ URL ကို Browser မှာ ဖွင့်ပြီး Swagger UI ကို အသုံးပြုနိုင်ပါတယ်။



http://127.0.0.1:8000/docs



ဒီ Documentation ကနေ—



- ရရှိနိုင်တဲ့ API Endpoints တွေကို ကြည့်ရှုနိုင်ပါတယ်။

- Request Body နဲ့ Data Schemas တွေကို ကြည့်နိုင်ပါတယ်။

- လိုအပ်တဲ့ HTTP Headers တွေကို လေ့လာနိုင်ပါတယ်။

- API တစ်ခုချင်းစီကို Browser ကနေ တိုက်ရိုက် စမ်းသပ်နိုင်ပါတယ်။
