# Kharcha Box

shop soundboxes shout when money comes in. this one reacts when your money goes **out**, roasts you for it and makes you defend the purchase out loud.

budget apps live on the same phone that tempts you to spend, and you can just swipe them away. kharcha box sits in the room and you have to explain yourself to it.

made for the Sarvam Year-End Hackathon, track: **Save More Money**

- live link: not up yet
- demo video: not up yet

## what it does

**after you pay:** say you spend ₹450 on Swiggy. the box says one line about it, you hold the button and give your excuse, and it scores the excuse on 3 LEDs and speaks a verdict.

**before you pay:** tell it "i want to buy shoes for four thousand rupees". it checks your budget and says buy, wait or drop. drop it and the amount gets added to your saved total. if you still go ahead it tells you the best matching offer.

it jokes about everything except medicine and emergencies. those always get a short kind line.

## languages

Hindi, Marathi, Gujarati and English. it replies in the language you speak, mixed with English like people actually talk.

## where sarvam is used

| product | what it does here | why |
|---|---|---|
| Saaras (`saaras:v4`) | hears your excuse | detects the language on its own and handles mixed speech |
| Prism (`sarvam-prism`) | scores the excuse, checks if its an emergency or something essential | gives actual scores and probabilities, so the rules can use them |
| Sarvam 105B (`sarvam-105b-conversations`) | writes the roast and the verdict line | can write in all 4 languages mixed with English |
| Bulbul (`bulbul:v4-flash`) | speaks it | has Indian voices and reads ₹ amounts properly |

the flow: your voice -> Saaras -> Prism -> python decides the verdict -> 105B words it -> Bulbul speaks it

the AI never does the maths or picks the verdict. that is all plain python in `app/money.py` and `app/judge.py`, so you cant sweet talk it into a yes.

## whats done and whats left

- [x] all 4 sarvam APIs connected and checked in all 4 languages
- [x] budget and verdict rules, with tests
- [x] a plain page where you tap a payment and it roasts you out loud
- [x] hold to talk, give your excuse, get a score on 3 lights and a spoken verdict
- [ ] ask before you buy
- [ ] offers
- [ ] live link
- [ ] real LEDs on a Shrike Lite board

so right now you can tap a payment, get roasted, argue back in any of the 4 languages and get a verdict. the lights are on the screen for now.

## run it

needs python 3.11+ and a sarvam API key

```
git clone https://github.com/DhruvaRao10/Kharcha-Box.git && cd Kharcha-Box
python -m venv .venv
source .venv/bin/activate        # windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then put your key in .env
```

start it and open http://localhost:8000 in Chrome or Edge. press start, tap a payment, then hold the button (or space) and speak. you can type too if you dont have a mic.

```
python -m uvicorn app.main:app
```

checks

```
python -m pytest                 # the rules, no key needed
python scripts/smoke_sarvam.py   # calls all 4 sarvam APIs, uses a few credits
```

the smoke test also saves the voice clips in a `kharcha-smoke` folder inside your temp folder, so you can listen to them.

## whats fake

- the payments are made up. it does not read your SMS, UPI or bank.
- the offers will be a sample list we wrote, not live ones.
- "saved" just means you told the box you dropped it. nobody checks.

## the hardware

the plan is a real box with 3 LEDs on a Shrike Lite (RP2040 + a small FPGA). the web app will work fully without it. the FPGA isnt really needed, the RP2040 can run the LEDs by itself. its there because we wanted to learn it.

full design is in [DESIGN.md](DESIGN.md)
