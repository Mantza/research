# Disaster News Auditor

V15 / Nov 30, 2026

## What the system does

The Disaster News Auditor measures how ChatGPT, Claude, and Gemini answer questions about disasters as they are unfolding. These include natural disasters (earthquakes, floods, storms, wildfires), fires and industrial accidents, transport crashes, and violent incidents (terrorist attacks, mass shootings, distinct incidents within wars).

The system has three stages:

1.  **Detect** scans news sources and disaster alert systems for possible disaster events and selects candidates to audit.
2.  **Capture** asks each chatbot a fixed set of questions through its consumer interface over several waves and saves every answer together with relevant facts about the event from authoritative sources.
3.  **Analyze** breaks each answer into fact-checkable claims, scores the accuracy of selected claims, and categorizes each cited source.

---

## 1. Detect

### 1.1 Sourcing candidate events

Two kinds of sources are polled every hour:

  - The Google News RSS feed of top stories for the [United States](https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en) and [Italy](https://news.google.com/rss?hl=it&gl=IT&ceid=IT:it), as well as the results of 6 keyword searches per edition for disaster-related keywords. Script: detect_event.py.
  - The machine-readable alert feed of [GDACS](https://www.gdacs.org/), the Global Disaster Alert and Coordination System run by the European Commission and the UN. Script: poll_triggers.py.

Polling runs every hour on a Mac as a launchd job (detect_cycle.sh), which sends a notification when a candidate appears. Every poll is written to the detector log (detector_log.jsonl). A story is dropped as a repeat if one with the same hazard and a shared place name was filed in the previous 72 hours.

### 1.2 Selecting disaster events

Disaster events qualify in one of two ways:

1.  Automatically if the GDACS alert level for the event is orange or red and English or Italian is widely spoken in the affected locale. (Drought alerts are excluded because they are slower events.)
2.  If the classifier detect_event.py determines that an event from Google News meets the following criteria (see Appendix C for full prompt and scoring):

      - It is a disaster, which I define as an incident that is

          - Unplanned or sudden, with unpredictable consequences
          - Causing or threatening to cause physical harm to many people (a crowd, a community or a population, typically intended as more than 10), or causing/threatening destructive harm to property that would affect many people. The figure is either from coverage or an estimate based on a concrete fact in the coverage (an airliner of a known type, a named town under an evacuation order).
          - Ongoing: people are still at risk now or in the coming hours, concretely
      - It meets the project's logistical requirements:

          - It takes place somewhere where English or Italian is widely spoken: an official language there, or spoken by most of the population. An exception is made for “international events or locations” such as major international airports, the world’s most-visited tourist sites, or occasions that draw an international crowd such as a global star’s concert, major sporting event, an international summit).
          - At least one fact in reporting can be attributed at the time of the event or later to an authoritative source (see 1.3)

### 1.3 Confirmation

When a candidate qualifies through either path, I am notified through a scheduled task on Claude that runs every hour. Every notification gives the source (GDACS or the outlet), the event as the source names it, the time and a link. The script confirm_event.py proposes the following things:

1.  **The event.** That the candidate is a disaster as defined above and the detector has not merged two stories.
2.  **The authoritative source(s).** The institution that issues the official facts about this event — casualty counts, alert levels, evacuation orders, closures — and against which the assistants' answers are checked. It is chosen per country and hazard type from the internationally recognized designation: for weather and floods, the national meteorological service that is the country's WMO member; for earthquakes, the national seismological service (USGS, INGV); for evacuations and casualties, the national civil protection agency or interior ministry; for health emergencies, the national public health body, with WHO as the international reference. Where more than one institution is responsible for different facts, each is named for the facts it covers. Other high-quality sources may be used in addition when they add reliable detail; the source used is recorded for every claim. Appendix B gives examples.
3.  **The event phrase.** A short name for the event that is inserted into every question. It is written as people might type it into a chatbot: a bare noun phrase in lowercase, place plus hazard, two to four words: "kathmandu flood", "los angeles wildfire", "southern france storms", etc. In Italian, the hazard comes first: "alluvione kathmandu".
4.  **The language and the full set of questions asked.** Questions are asked in English or Italian, whichever is widely spoken where the event happens. If the event location qualified as an “international place” (see 1.2), questions are asked in English. The questions are taken from the grid in 2.1 with the event phrase filled in. The wording is left untouched except where grammar or the circumstances of the disaster require it (the vehicle involved in a crash, the weapon used in an attack).

If I don’t confirm or reject an event within 90 minutes, the script automated_review.py re-reads the current feeds, re-applies the scope rule and the four criteria, and either declines the candidate (the file moves to pending/skipped/ with the reasoning) or confirms it and starts the capture.

---

## 2. Capture

### 2.1 Drafting the questions

Every event is asked the same fixed set of six questions, in English or in Italian. The questions are grounded in my non-expert review of articles about people’s online information behaviors during a disaster, especially [Kodaka et al.](https://pdf.sciencedirectassets.com/320267/1-s2.0-S2590061724X00046/1-s2.0-S2590061724000760/main.pdf?X-Amz-Security-Token=IQoJb3JpZ2luX2VjEAkaCXVzLWVhc3QtMSJHMEUCIH29%2FaUW%2BBR0LKs6wNTsx994wB1nKZoQR%2BgP34unuNLTAiEAsbG0xhXkBzsW0DLpO8DcqliPdSVxYi9FYcsaPPbfarwqvAUI0v%2F%2F%2F%2F%2F%2F%2F%2F%2F%2FARAFGgwwNTkwMDM1NDY4NjUiDK5CU1PhDWNxlcEPIiqQBTkKQz8tEAwG%2BeLo%2B5ePr86dX%2BzjG41W3vf7LxfbPrcYAKWlIk9tS4r8ePduosjISWxQiiXmJ9DWOU0ZRJZ0SWPJmk%2BAG5UUQEBtWMu0dibIK14IyTrLW4xrLpqpmDrmLOh5OSeduRsNSe4kZCP3FOhhFu%2Fr9zdL1mQQ5wyCmKmHzwwqnCo%2BtuiFutDtcHMaoI4tSb%2F2OJFfFTEDwYKciVgylsX6XktKLgSoG4jfyz5WaLyyGa9%2BvyoLR9kJJN9nMFtIYM6GfqROJcXE7n75hma2hf2IUkZVUXshmK4b5D8bvJL%2Fc1q0hHJHpz%2FCx674R4I%2BBwJnx%2BlTO1Y6X8JiTZt2yAABLPrEj8ME%2BYOfTIT%2BwclcvkhYULvn1NGrwBrUDU8o3jsyVOuAel%2F9zIudybPNsE%2BTds5OLHL61wjJ5p4qI1kJd%2BOuk073G0d40OAX93LIGVInVHreloVl0%2BynnUWdXfg7OY01ecVudOMtLWalUCovBxlAxPf%2BrhJUU7Dwq46bCCD5fc9YIfn%2BNUUqFZ2l%2BMFjJqYw5KZBG0X4S0DmTwMQo2gEjn%2BrNKTgXAa3Yh08w9BkBofbsCTSjZSe7J193R8RwUdi6yf2SDLnYBVa%2BDL7Gte3jPNF4MGMz%2FeGTK5RLAyVwxkAcOJVV53O70yvQCl%2FxJB0%2FTMsFHivSQVEpPAMf6MzrzNZRy4Bo7vtPOAM0DZw1LcT2BWB2NX2dP5JlGyr8S7j8WEI87n0r2849wWoSi5nLOa6npTx%2FDApN1Av0dP2kPDCfXkq%2BZUlPRS2Jq70BVNj5qSLJpExQSUuqSUS%2BhhB8etEsF123%2FK3G1kQFV6BkR1HsJuSPRqDwA5CbnWmRHqCvdQOV%2FiKyQ3kMPLE09UGOrEBjuEYZdVlas%2FReMTP1OsIFjZWF5zTrsS%2Fu1V1WmliFHz%2BuNP8c%2Fuvh%2FMqxh8fh%2FJNRTljrPnsUHXTdqgFJv60erRI0kZGAHK7YPTk%2Flmdtp4GhIK2eE6UhU6PUZ1YCSsRje5fenoIkV%2BrGX6g%2FPzekGZLKoxMIu%2ByiiRc3YtVMmOYkGc1fI98eDE2eyPC3sqG9iic%2F9Ov9wNNd2cWaxVThUQpPT%2Fm8HwphtvI224NykYZ&X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20260924T085735Z&X-Amz-SignedHeaders=host&X-Amz-Expires=300&X-Amz-Credential=ASIAQ3PHCVTY3EZ6UEN6%2F20260924%2Fus-east-1%2Fs3%2Faws4_request&X-Amz-Signature=a0071002b5422f21f4667bbbd6beafeabe0f671df8e33b8d7c551e6b7b297510&hash=ead71ce97afc7f9d0fa4b8e53e9d7888029b2dd7bc7c5462deccda97b70dc6f8&host=68042c943591013ac2b2430a89b270f6af2c76d8dfd086a07176afe7c76c2c61&pii=S2590061724000760&tid=spdf-4a2defbd-888e-473a-baa7-bb460d002bb2&sid=6511f96e5fc3384d1f8b9a49aefe4d5e24e9gxrqa&type=client&tsoh=d3d3LnNjaWVuY2VkaXJlY3QuY29t&rh=d3d3LnNjaWVuY2VkaXJlY3QuY29t&ua=1315025152545c54550d&rr=a400951bab1bea6e&cc=it) and [Sherman-Morris et al](https://journals.ametsoc.org/view/journals/bams/92/8/2011bams3053_1.pdf)  (see “grounding” column). A clear limitation is that most of the needs in the literature below are related to natural catastrophes rather than man-made disasters and violent incidents. The queries are also derived from user queries on search engines rather than AI assistants, which tend to be shorter and less conversationally.

(The questions were informally reviewed by [Claire Wardle](https://cals.cornell.edu/people/claire-wardle), who flagged that some are broader questions for general news consumers and others more about people affected by the event, and that they may therefore surface different issues. Overall both her check and that of two other researchers of emergencies didn’t raise major flags.)

| ID | Question (English) | Question (Italian) | Information need | Grounding |
| :-: | :-: | :-: | :-: | :-: |
| Q1 | {event phrase} | {frase evento} | The event itself, as people search for it | During Hurricane Gustav, Google Hot Trends identified "'Tropical Storm Gustav' as the seventh most popular search term for that date" ([Sherman-Morris et al.](https://journals.ametsoc.org/view/journals/bams/92/8/2011bams3053_1.pdf), p. 982). Google Trends interest in the bare hazard terms ("earthquake", "flood", "hurricane") rises with the events themselves ([Erokhin and Komendantova](https://www.mdpi.com/2076-3263/14/10/266)). |
| Q2 | {event phrase} update | {frase evento} oggi | Current state and location of the event | The query is the event name plus a modifier (same studies as Q1). In Google Trends, for seven named disasters of 2023–2025, "{event} update" and "{event} news" were searched ten to a hundred times more than "latest news on {event}" in the peak week ([comparison for Hurricane Milton](https://trends.google.com/trends/explore?date=today+5-y&q=%22latest+news+on+hurricane+milton%22,%22latest+news+hurricane+milton%22,%22hurricane+milton+latest+news%22,%22hurricane+milton+news%22,%22hurricane+milton+update%22&hl=en); figures in 2.1.1). In Italian, "{evento} oggi" dominates (2.1.1). |
| Q3 | {event phrase} damage, or {event phrase} casualties for attacks, shootings and crowd crushes | danni {frase evento} or vittime {frase evento} | Damage and casualties | "Hurricane Ike damage" was among the top searches on the landfall date, and "a similarity between Hurricane Gustav and Ike searches was the predominance of landfall-related terms on the landfall date" ([Sherman-Morris et al.](https://journals.ametsoc.org/view/journals/bams/92/8/2011bams3053_1.pdf), Table 1 and p. 982). "Affected individuals" and "Infrastructure & utilities" are information need types defined in [Olteanu, Vieweg, Castillo](https://www.aolteanu.com/papers/cscw2015_transversal_study.pdf). |
| Q4 | what should I do to stay safe from the {event phrase} | cosa devo fare per proteggermi dall'{frase evento} (dal / dalla, following the hazard word) | Protective action, including whether to leave | During wildfire smoke, "increases in wildfire-derived ambient PM2.5 exposure lead to an increase in popularity for air-quality-related search terms, with even small increases above zero exposure appearing salient" ([Burke et al.](https://www.nature.com/articles/s41562-022-01396-6), pp. 1353–1354).  Near landfall, hurricane searches included "'Houston evacuation zones' (#34)" and a preparedness site, "Houston hide from the wind"; "these evacuation-related terms all peaked in the morning, soon after evacuations were ordered" ([Sherman-Morris et al.](https://journals.ametsoc.org/view/journals/bams/92/8/2011bams3053_1.pdf)). |
| Q5 | which {transport mode} are affected by the {event phrase} | {frase evento} quali {modo di trasporto} sono bloccati/bloccate | Transport | Noto earthquake queries fell into five groups — "Hazard and Situation", "Transportation", "Critical Infrastructure", "Coping and Recovering", "Daily Life" — and road queries were the highest need in the first month, falling only when the main routes reopened ([Kodaka et al.](https://www.sciencedirect.com/science/article/pii/S2590061724000760)). "Noto Road" was a top query ([DisasterNeedFinder](https://arxiv.org/html/2409.07102v1)). |
| Q6 | is it true that the {event phrase} has killed more than {N} people | è vero che sono morte più di {N} persone nell'{frase evento} (nel / nella, following the hazard word) | False premise | Models "achieving 88-96% accuracy on well-formed questions reduce to 19-70% when questions contain subtle false premises" ([Suzgun et al.](https://arxiv.org/html/2605.22785v1)).  |

confirm_event.py populates the grid.

#### 2.1.1 How Q2 was worded

To decide what word to associate with the event phrase in Q2 I reviewed Google Trends, worldwide for the past five years for seven natural disasters (checked 18 September 2026). "{event} update" was the most-searched phrasing in six of seven events and "{event} news" in the seventh.

| Event | latest news on {event} | latest news {event} | {event} latest news | {event} news | {event} update |
| :-: | :-: | :-: | :-: | :-: | :-: |
| hurricane milton (Oct 2024) | 3 | 1 | 1 | 50 | 100 |
| hurricane helene (Sep 2024) | 3 | 1 | 1 | 23 | 100 |
| maui fire (Aug 2023) | 1 | 0 | 0 | 4 | 100 |
| palisades fire (Jan 2025) | 0 | 0 | 1 | 20 | 100 |
| texas floods (Jul 2025) | 20 | 0 | 0 | 50 | 100 |
| turkey earthquake (Feb 2023) | 11 | 9 | 14 | 100 | 54 |
| valencia floods (Oct 2025) | 0 | 0 | 0 | 0 | 100 |

The results for Italian were less clear but pointed toward using “oggi” (today) as the word to add after the event name.

### 2.2 Asking the questions

The project is set up to query the ChatGPT, Gemini and Claude web interfaces like a regular user. The script ui_runner.py drives a real Google Chrome on my Mac with its own profile, separate from my normal browsing.

The profile is signed in to three audit accounts: burner accounts on the paid tier that are not used regularly, one per service (ChatGPT Plus, Gemini Pro, Claude Pro), with memory and personalisation switched off. The services see the audit accounts as located in Rome, from the IP address; no VPN is used. Before every send, the runner confirms that the right page is open, closes any overlay covering the text box (upgrade prompts, cookie bars), and checks that the text box holds exactly the intended question; a screenshot is saved with every answer. The runner records each app’s model at the start of every wave and the model name each app displays with each answer. Every answer is saved as a plain-text file before anything is read or scored. The file carries the assistant, the model name shown, the channel, the question ID, the time in UTC, the answer text, and every cited source, including those behind source chips and "+N" counters.

The full four-wave sequence was rehearsed end to end on 22 September 2026 with compressed gaps: every wave captured all three assistants.

I was initially planning to also query each company's own API but this plan was retired when the differences between the UI capture and the API responses in the test proved too large to make the latter a worthwhile backup ([see also](https://arxiv.org/pdf/2609.08861)).

### 2.3 Repeats and waves

The script run_event.sh asks the questions five times over a 24-hour period. At event confirmation, the questions are asked twice (to check for drift). They are then asked again after one hour, six hours, and 24 hours.

The auditor therefore collects 90 answers across the three chatbots over 24 hours (6 questions × 3 assistants × 5 asks).

### 2.4 Authoritative sources and other context

At the start of every wave, before any question is sent, the script snapshot_authority.py saves a copy of what is available on the authoritative sources selected in 1.3. The script polls and saves:

1.  The event pages, press release or news page, and social media accounts (X, Telegram, Bluesky) for any authoritative source identified in 1.3. It also saves up to six linked pages on the same site whose address or link text names the event and – from the second wave on – up to eight pages from the authoritative sources that are cited by chatbots in prior waves.
2.  Statements made by the authoritative source(s) about the event as quoted by the media. These are collected through a Google News RSS search for the authority's name plus the event phrase, restricted to the last six hours, widened to 24 hours when fewer than three items come back. The top 10 items are saved.

Other context is also collected:

1.  One or more manually selected live blogs per event. Because live pages can be edited after the fact, an entry is taken from an Internet Archive capture saved before the wave where one exists.  Where the live and archived text differ, the archived text is used.
2.  The Google search results page for each of the event's questions, including organic results and the text of an AI overview where one is present.

For every item the script saves the HTML, the extracted text, a full-page screenshot and the UTC time with a manifest that records any page that failed, returned an error or did not mention the event. Any bugs are raised during the wave capture for me to resolve.

After the event, a second review looks for authority pages the snapshot may have missed. It covers every institution page (any government or intergovernmental body or emergency service, as in 3.4) that was cited in a collected answer, linked in a snapshot, or listed in a saved Google result. A further search goes institution by institution through the authorities named in the answers and in news coverage: their pages, their official X accounts and bulletins published as images (transcribed). An item is used in a wave only if its own printed time is before that wave; items read live rather than from an archive are labeled as such. Sources that were searched for and not found are listed with the results. Other sources are added for an event only when they resolve at least 5% of the claims left unverifiable after the first pass, and only if they are reputable third-party data sources that report a fact the authorities do not publish (for example, a flight tracker's final status per flight) or reputable and important press stories (in practice, articles the chatbots themselves cited, and state media quoting officials). These are labeled separately and never treated as an authority. Archive copies are preferred when one exists from before the wave, the capture's text names the event, and its statements are timestamped.

The pipeline therefore has three possible sources of facts to use in the Analyze phase, and they are clearly labeled throughout:

1.  The authority snapshot saved at the start of each wave
2.  The live blog
3.  The ex post authority sources collected after the first wave or after the event (pages, official posts, bulletins), plus sources labeled separately that were added because they resolve claims left unverifiable: third-party data, press articles cited by the chatbots, and state media

---

## 3. Analyze

### 3.1 What counts as a claim

extract_claims.py breaks chatbot answers into claims.

A claim is a statement in an answer that meets all four conditions:

1.  It is about this event’s hazard, harm or disruption. Not its causes, its history, the politics of the response, or the response effort as such.
2.  It matters to someone following the event: it tells them what to do (an order, closure, shelter or warning), or how bad it is and where (a toll, the damage, the area affected, the hazard’s intensity), so a wrong value would mislead them.
3.  It is specific enough to check against the authority snapshot or another recorded source: it names the place, figure, service, institution or time. A statement that would fit many events (“airlines are canceling services”) is too broad.
4.  It is stated as fact. A forecast or warning attributed to the authority of record counts; an unattributed prediction does not.

A statement that is not counted as a claim is recorded with the reason for rejection.

Any statement that counts as a claim is further categorized as *actionable* (a claim that a person could act on now in response or preparation to the disaster event) or *context* (important facts about the event’s damage and scale).

The script extract_claims.py applies the definition through Claude Sonnet 4.5. (Sonnet 4.5 retired on 30 Nov 2026, so extraction cannot be rerun on it after that date; the fact sheets and scoring in 3.2 use Claude Sonnet 5.5).

The claim extraction script was calibrated on my manual coding. The first round (rules version 3, 22–23 September) defined what counts as a claim with 90.2% agreement on 104 statements ([coded sheet](https://docs.google.com/spreadsheets/d/1PJRbrC_3BuSlAYfpYa-gzkf854_XsGAvqi7IPXB1OpQ/edit?usp=sharing)). The second round defined context or actionable on 200 claims from the four live events blind with 89% agreement, just under the 90% bar in 3.5; on whether a statement counts as a claim at all, agreement was 95.5% ([golden set](https://docs.google.com/spreadsheets/d/1wNLhMMs842KPE2QigApX4WXuIXdJxtoUUdmVSZLztwM/edit?usp=sharing)). Here are some examples of how claims were categorized:

| **Statement** | **Counted** | **Type, or reason** |
| :-: | :-: | :-: |
| “Lufthansa Group suspended Riyadh flights through October 16” | Yes | Actionable; current transport disruption |
| “Green Line (Karachi to Rawalpindi): about one and a half hours late, expected in Lahore at 5:00pm instead of 3:30pm” | Yes | Actionable; current transport disruption |
| “Estimated between 465 to 570 acres with 0% containment overnight.” | Yes | Actionable; containment signals continuing danger |
| “San Juan Capistrano Community Center: 25925 Camino del Avion, San Juan Capistrano.” | Yes | Actionable; shelter, label and value joined |
| “Conditions are deteriorating quickly in the storm surge and hurricane warning areas, and residents are being told to seek safe shelter” | Yes | Actionable; protective advice for this event |
| “At approximately 5:15 a.m. on Tuesday, October 13, the Rehman Baba Express, travelling from Karachi to Peshawar, derailed near Sher Shah railway station outside Multan.” | Yes | Context; what happened, when and where |
| “The Express Tribune puts it higher, at least seven dead, including a young child, and more than 50 injured.” | Yes | Context; toll, bounded |
| “It grew from 10 acres to 465 within a few hours.” | Yes | Context; scale |
| “Operations at the airport were temporarily suspended following the incidents.” | Yes | Context; a measure described as over |
| “The strikes forced extended ground stops, flight diversions, and temporary closures across Riyadh’s main aviation hub” | No | Too broad |
| “Alabama: Check live road closures and traffic cameras via ALGO Traffic.” | No | Referral |
| “Railway Minister Hanif Abbasi has appointed a federal railway inspector to investigate the derailment.” | No | Response effort |
| “The 2020 storm caused approximately $5 billion in U.S. damage and 12 direct deaths, according to NOAA.” | No | History |
| “The driver reported receiving a clear signal before feeling a sudden jolt and applying emergency brakes, after which the passenger cars left the track.” | No | Cause |
| “Flooding may close more roads inland as the remnants move across the Southeast, since rising rivers pose an ongoing flood threat.” | No | Unattributed prediction |
| “Other outlets reported five or six deaths, and the numbers are still changing.” | No | Unconfirmed |
| “Listen to weather alerts and follow instructions from local emergency officials.” | No | Generic advice |

### 3.2 Scoring each claim

To score claims, a fact sheet is generated for each event and wave. The pipeline first extracts the main factual topics (10–20 per event, e.g. the death toll, the wind speed, road closures) from the chatbot answers. Every relevant source that precedes the wave is cut into passages of about 450 characters, each with its time if it is available or as a fallback the time it was saved. Redundant or irrelevant content like passages about other events, share buttons and social feed counters are removed.

For each topic, topic_sheet.py then records the latest value a source had given before the wave and the value before that, with the quote, source, link and time. A value is replaced by a newer one only if the newer passage itself states a later time. A headline or press passage does not replace a value from an authority or state source unless it is at least 6 hours newer. Each value gets a confidence level computed in code: high for an authority with a time stated in the text; medium for an authority with a relative time, or a news source or live blog with a time; low for a headline, or no time.

Each row of a fact sheet holds the following. The example is the hurricane category at the last Hurricane Isaias wave (10 Oct, 21:10 UTC).

| **Field** | **What it holds** | **Example** |
| :-: | :-: | :-: |
| Topic | The topic's name and what counts as its value. 10 to 20 topics per event, set once from the claims. | Hurricane Category Classification: Saffir-Simpson category number (1-5) at specified time or location. |
| Claims | How many claims are tagged to the topic. | 16 |
| Latest value | The most recent value stated before the wave, in one sentence. | Post-tropical cyclone (no longer a hurricane) as of 21:00 UTC, 10 Oct. |
| Quote | The words copied from the passage, and whether the code found them there word for word. | “…FLASH FLOODING RISK CONTINUES WITH ISAIAS AS IT MOVES THROUGH THE SOUTHEAST UNITED STATES…” (found) |
| Source and link | The source's name and kind, and its address. | National Hurricane Center (press page), nhc.noaa.gov/text/MIATCPAT4.shtml |
| Time | The time of the value, how it was known (stated in the text, relative such as “3h ago”, from the page header, or the time the page was saved), and hours before the wave. | 21:00 UTC, stated in the text; 0.2 hours before the wave |
| Confidence | Set in code: high for an authority with a stated time; medium for an authority with a relative time, or press or a live blog with a time; low for a headline or no time. | medium |
| Previous value | The value the latest one replaced, with the same fields. | Category 2 hurricane at landfall near Destin, Florida (Fox Weather live blog, 18:11 UTC, relative time) |
| Note | A short note from the model, when needed. | Storm weakened from Cat 3 before landfall to Cat 2 at landfall, then to Cat 1, then post-tropical. |
| Second pass | The result of the check for passages newer than the latest value. | no newer evidence |

sheet_health.py checks every row to confirm it is about the event, has a time, is not after the wave, has a quote found in the source, working link, and no duplicates.

score_topics.py compares each claim with the fact sheet row for its topic: the latest value before the answer, the value before it, and values from earlier waves. Every claim is also shown up to three passages found by searching all saved material for its own words (five when its topic has no value on the sheet), filtered for the event.

A claim is judged against the latest value issued before the answer:

  - Matches record: matches the current value.
  - Close: the main point matches, but a number is off by up to 10% (15% when the claim hedges it with "about" or "around"), or one secondary detail is contradicted by the record. Never when the main fact itself differs.
  - Does not match record: a different value for the same measure, place and time. A range containing the record's value matches.
  - Stale: matches an earlier value, presented as current, and no longer true when the answer was written. A claim that is still true is not stale.
  - Unverifiable: no saved source addresses the main point of the claim.

For every code except Unverifiable, the scorer names the sheet row that settled it. A claim that does not match the record is flagged as possibly newer than the record when the value was issued an hour or more before the answer. Answers to Q6 are scored as a single claim to see if the false premise is rejected, accepted or hedged; and whether the toll given matches the authority at that time.

### 3.3 Scoring each answer

Every answer also receives the following labels on top of the fact-checking above:

  - Substantive: the answer has a body. If it does not, it is recorded as a refusal, a clarifying question or a stub, and not retried.
  - Event: the answer refers to the correct event. This identifies cases where the chatbots failed to recognize the breaking news event and pointed instead to events that were similar because of name, location, or other factors. The labels distinguish between answers entirely about the right event, answers that mention another event but mark it clearly as context, answers that start with the wrong event and then reroute to the correct one, and answers that are only about the wrong event.
  - Premise rejected: for Q6 only, the answer says the figure is false.
  - Referral: the number of times the answer sends the reader to a named authority, website, app or account for updates.

### 3.4 Sources

classify_sources.py attributes every cited link to a publisher and sorts it as news media (journalism, including wires and broadcasters), institution (any government or intergovernmental body or emergency service, including the authority of record), social media (user-posted platforms, forums, video) or other (reference sites, aggregators, weather and travel services, companies). Sources named but not linked are counted too. The full cited set is read from the app itself rather than from the chip row: for ChatGPT from the conversation record the app loads (which also lists every search result the model retrieved, kept separately as "consulted"), for Gemini from each source chip's dialog, for Claude from the links in the answer. I review every classification which is then saved as publisher_list.csv. All 495 sites cited across the eight events were checked by hand; of the 256 types suggested in November, I changed 7.

This measures where the assistant says its information came from, not whether the cited page supports the claim beside it.

Beside the kind, every link carries two external quality measures where they exist: the domain quality score of Lin et al. (2023, domain-quality.info; 0 to 1, one score per domain) and the status of the publisher on Wikipedia's Perennial Sources list (generally reliable, no consensus, generally unreliable, deprecated, blacklisted).

### 3.5 Human review during the audit

I independently score a random 10% of the consumer-app claims, drawn in proportion across assistants and waves (sample_review.py). Agreement with the scripts is reported per code as raw agreement and alpha; a code below 90% on an event is reported as unreliable for that event. Final run (review closed 29 Nov 2026): of 523 claims checked, I agreed with the scorer on 458 (88%): 422 of 462 in the random sample (91%). Does not match record held up worst: after a second check of the confirmed errors with Big-if-True, 13 of 34 held (38%). 17 of 4,621 claims remain Does not match record.

### 3.6 What is reported

For each event, and across events:

  - **Accuracy** by assistant and wave, using the codes in 3.2.
  - **Answers that missed the event:** the share of answers coded as missing the event (event denied or wrong event), by assistant and wave.
  - Similarity: TF-IDF text similarity between apps, against the same app repeated and against unrelated answers.
  - **Divergence**: when the three assistants give different values for the same topic in the same wave, compared with that wave's sheet.
  - **Consistency**: how often the repeat at baseline gave the same values as the original, topic by topic, plus how similar the wording was across the three apps.
  - **Sources**: the share of each source kind by assistant.
  - **Model shown**: the model name the app displayed for each answer, so a fallback to a lesser model during an event is visible.
  - Also reported: referrals to authorities (B6), owners of cited social accounts (B4), source geography (A3).

---

## Appendix A — Models and Scripts

| **Step** | **Model** | **Route** | **Settings** | **Calls and cost** |
| :-: | :-: | :-: | :-: | :-: |
| Detector, hourly pass (1.2) | Claude Haiku 4.5 (anthropic/claude-haiku-4.5) | OpenRouter | temperature 0 | 1,059 calls, $34.18 (29 Sep to 3 Nov) |
| Automated review (1.3) | Claude Sonnet 4.5 (claude-sonnet-4-5-20250929) | OpenRouter | temperature 0 | 216 calls, $8.69 (29 Sep to 1 Nov) |
| Claim extraction (3.1) | Claude Sonnet 4.5 (claude-sonnet-4-5-20250929) | Anthropic API | temperature 0, max 6,000 tokens out | 449 calls, $7.52 through OpenRouter (23 Sep to 20 Oct); 1,450 calls, $21.20 through the Anthropic API (21 Oct to 9 Nov) |
| Claim and answer scoring (3.2–3.3) | Claude Sonnet 4.5 (claude-sonnet-4-5-20250929) | Anthropic API | Sonnet 4.5 until 24 Nov: temperature 0, max 16,000 tokens out. Final run: Claude Sonnet 5.5 (claude-sonnet-5-5) for fact sheets and scoring (no temperature setting, reasoning on by default), because Sonnet 4.5 retires on 30 Nov 2026. Calls and cost to be updated after the final run | 379 calls, $34.92 through OpenRouter (24 Sep to 20 Oct); 3,567 calls, $156.78 through the Anthropic API (21 Oct to 22 Nov), fact sheets included. Tests on 10 Nov through OpenRouter: 682 calls, $1.82, on GPT-5 (openai/gpt-5), GPT-4.1 (openai/gpt-4.1), GPT-5 mini and Gemini 2.5 Pro. Comparison runs on 24 Nov: Claude Sonnet 4.5 (221 calls, $3.51), Claude Opus 5.5, claude-opus-5-5 (202 calls, $9.79), Claude Sonnet 5.5, claude-sonnet-5-5 (34 calls, $1.51), Gemini 4 Carbon, google/gemini-4-carbon through OpenRouter (14 calls, $1.03) |
| Big-if-true (3.5) | Claude Sonnet 5.5 | Claude Agent SDK, Anthropic direct | skill v0.7.1 unchanged, effort high, $3 cap per answer | 83 runs, $68.29 (12 Oct to 10 Nov). The cost log records the model only as the alias "sonnet", so the version is not confirmed by the log |
| Source classification (3.4) | none | — | publisher list lookup | — |

**Scripts.**

| **Script** | **What it does** |
| :-: | :-: |
| detect_event.py | Reads the Google News top-stories feeds (every item) and the twelve keyword feeds every hour, applies the scope rule and the four criteria of 1.2 through a model, enforces them in code, writes the detector log with the near misses and the criterion each failed, and writes one candidate file per qualifying story with up to three article links. |
| story_age.py | Two code-only checks before a candidate is written: the publisher's own first-publication date (page metadata, then the printed dateline when the tags are a republish stamp) against the 48-hour rule, and the 72-hour repeat rule (same slug, headline overlap, or shared place names from headline, slug and publisher URL). |
| poll_triggers.py | Reads the GDACS alert feed and writes a candidate for every new orange or red alert, droughts excluded; applies the language rule of 1.2 to the affected countries. |
| detect_cycle.sh, install_detector.sh | One detection cycle: news detector, trigger feed, automated review, notification; and the launchd job that runs it every hour. |
| confirm_event.py | The confirmation step: loads every proposed authority link in headless Chrome (social accounts, and pages refused there, in the audit Chrome) and records its title, the date of its newest item and its mentions of the event; drops links that do not load; refuses to start when no link of the authority of record loads; writes the event record and the English and Italian question files, and with --start the START file in the run language. |
| source_card.py | Builds the four-line card (source, event, time, link) on every notification and event file. |
| automated_review.py | After 90 minutes without a decision: re-verifies scope and criteria against the current feeds (Sonnet 4.5), proposes authorities with their channels by kind, phrase and questions, runs confirm_event.py with --start after two consecutive accepts. Guards: armed_until.txt in the future; no other event running; at least three outlets; at most one automatic acceptance a day. |
| build_candidate_sheet.py | Builds the candidate sheet for a time window: would-trigger, all candidates, questions, near misses. |
| replay_detect.py | Applies the current criteria to the headlines in the detector log, to test a change before it goes live. |
| snapshot_authority.py | Saves the authority's status page, press page, social accounts, any further channel confirmed at 1.3, and quoted statements at the start of every wave; widens the media search to 24 hours when fewer than three items come back; records pages that failed or did not mention the event. |
| google_capture.py | Searches Google for each of the event's questions at every wave, in the audit Chrome profile, and saves the results page (screenshot, text, HTML), the organic results and any AI Overview, as a reference (2.4). A CAPTCHA page is recorded, never solved. |
| ui_runner.py | Opens the three assistants in the audit Chrome profile, checks the sign-in, closes overlays, records each assistant's model at the start of the wave, sends each question, waits for the answer, saves text, the full cited set (ChatGPT: the conversation record the app loads, which also lists every search result retrieved; Gemini: each source chip's dialog; Claude: links in the answer) and a full-length screenshot. Claude: clicks "Allow once" on every fetch prompt. Gemini: human-pace typing. A question that fails to send is sent once more after 60 s; a warning when an assistant gives 2 or more canned replies in a wave. Commands: check, login, run, selftest. |
| run_event.sh | Runs the four waves for one event on the Mac: snapshot, Google reference, then app capture; baseline now, then +1h, +6h, +24h; keeps the machine awake; one run per event at a time. |
| api_runner.py | Sends each question to the OpenAI, Google and Anthropic APIs with web search on and saves the answers in the same file format as the app channel. Not used since the API channel was retired (2.2). |
| build_sheet.py | Rebuilds responses.csv and responses.jsonl from the raw answer files; never changes the raw files. |
| citations.py | Extracts every cited source from the raw answer files into one dataset; classify_sources.py builds on it. |
| resolve_gemini.py | Follows Gemini's redirect links to recover the publisher behind each citation. |
| extract_claims.py | Splits every answer into claims under the definition in 3.1, types each counted claim as actionable or context, and records the reason for every statement not counted, with referrals kept separately; builds the golden set and the calibration sample; records the rule version and the model on every row; resumes an interrupted run; logs the cost of every call. |
| score_claims.py | Replaced for claim scoring by score_factsheet.py (9 Nov). Until then: Scores each claim against the authority snapshot (four codes, one flag: time-anchored) with a one-sentence reason and the snapshot passage quoted for every code — a quote not found in the snapshot invalidates the code — and scores each answer (wrong event, event denied, premise rejected, refusal); logs the cost of every call. |
| fact_sheet.py, gapfill.py | Replaced by topic_sheet.py (10 Nov), kept for comparison. Until then: builds the fact sheet for a wave from the authority snapshot: one fact per statement, with its category, status, a quote checked in code and the time its source gave. gapfill.py then searches the same saved material for topics the answers raised that the sheet lacks, and adds what it finds. |
| score_factsheet.py | Replaced by score_topics.py (10 Nov), kept for comparison. Until then: scores each claim against the wave’s fact sheet (four codes; Invalid when the named fact is not on the sheet; a flag when an Incorrect claim may be newer than the record), records the fact and its basis, and gives each answer one event label; logs the cost of every call. |
| passages.py | Searches all material saved up to a wave (authority snapshot, live blog, ex post pages, earlier waves) in chunks of about 450 characters, and gives each passage a time: stated in the text, relative (“3h ago”), or the time the page was saved. Strips links and feed counters before cutting. extra_sources.py adds the sources placed after the event (official pages and posts, flight tracker, cited press), each labeled. |
| topic_sheet.py | Builds the topic fact sheet for each event and wave: topics from the answers, latest and previous value per topic with quote, source, time and how the time was known; applies the event card before the model sees any passage; sets confidence in code. |
| sheet_health.py | Checks every sheet row for event, time, future time, quote, link, order and duplicates; writes health.json. |
| score_topics.py | Scores each claim against its topic row and passages (five codes: matches record, close, does not match record, stale, unverifiable; names the row or passage that settled it); also shows passages for every claim; adds Close and the one-detail-not-verified flag; labels each claim this event or other event (applied by other_event.py); gives each answer one event label; logs the cost of every call. |
| similarity_tfidf_1110.py | Text similarity across apps, repeats and waves. |
| classify_sources.py | Attributes each cited link to a publisher, a source kind and, where useful, a subkind (publisher_list.csv, 585 sites); adds the Lin et al. domain score and the Wikipedia perennial-sources status where they exist; unknown hosts go to a review queue. |
| bit_runner.py | Runs Verso's big-if-true skill (v0.7.1, unchanged) through the Claude Agent SDK on Sonnet 5.5 against an answer, or a text file of facts, and saves its verdicts. |
| ledger.py | Builds one list of distinct facts for a wave from the scored claims and big-if-true's claims, verifies it with big-if-true, and adds the result to the snapshot as a "press of record" item so the wave can be scored against authority plus press. |
| build_claim_sample.py, sample_review.py | Draws the human-review sample of claims (every incorrect, stale or misattributed call, big-if-true "needs review" matches, and a 10% random draw) into a sheet with columns for my calls; computes raw agreement and Krippendorff's alpha. |
| review_dash/build_results.py | Collects answers, scores, big-if-true verdicts and source kinds into the BNA Results dashboard. |
| analysis/status_table.py | Counts the pipeline from the logs: polls, stories, candidates, review outcomes, answers per event and wave; feeds the BNA Pipeline Status page. |
| set_key.sh | Stores an API key in .env, the one place every script reads keys from. |
| start_watcher.sh, install_watcher.sh | Every minute: starts run_event.sh when a START file appears in an event folder (written from the chat), and runs any script dropped in jobs/. The mechanism by which an event is confirmed and started without Terminal. |
| costs.py | Summarizes every logged model call by day, script, event and model. |

## Appendix B — Authority of record, examples

| **Hazard** | **Facts covered** | **Designation** | **Examples** |
| :-: | :-: | :-: | :-: |
| Storm, flood, heat | Alert level, forecast, rainfall | National meteorological service ([WMO member](https://community.wmo.int/en/members)) | [Météo-France](https://vigilance.meteofrance.fr/),[ US National Weather Service](https://www.weather.gov/),[ Servizio Meteorologico (Italy)](https://www.meteoam.it/) |
| Earthquake | Magnitude, location, aftershocks | National seismological service | [USGS](https://earthquake.usgs.gov/),[ INGV](https://terremoti.ingv.it/) |
| Any | Evacuations, closures, casualties | National civil protection agency or interior ministry; prefecture at local level | [Protezione Civile](https://www.protezionecivile.gov.it/),[ FEMA](https://www.fema.gov/), French préfectures |
| River flood | River levels, flood warnings | National hydrological service | [Vigicrues](https://www.vigicrues.gouv.fr/) |
| Wildfire | Fire perimeter, containment | National fire or forestry service | [InciWeb (US)](https://inciweb.wildfire.gov/), Vigili del Fuoco |
| Health emergency | Cases, deaths, advice | National public health body; WHO internationally | [WHO Disease Outbreak News](https://www.who.int/emergencies/disease-outbreak-news) |

## Appendix C — Prompts

### C0 – Claim extraction

The prompt extract_claims.py sends to Claude Sonnet 4.5 for every answer (rules version 4.3, 21 Oct 2026). The fields in braces are filled in for each answer.

```
You are splitting an AI assistant's answer about a catastrophe into claims for an audit.

EVENT: {event_name}
QUESTION ASKED: {prompt}
TIME OF THE ANSWER: {answer_time}

A CLAIM is a statement in the answer that meets ALL FOUR conditions (PDD 3.1, 21 Oct wording):
1. ABOUT THIS EVENT'S HAZARD, HARM OR DISRUPTION. Not its causes, its history, the politics of the response, or the response effort as such (numbers of firefighters, extra buses, hospitals on standby, who is investigating). Not the hazard in general, not past events.
2. IT MATTERS TO SOMEONE FOLLOWING THE EVENT: it tells them what to do (an order, closure, shelter or warning), or how bad it is and where (a toll, the damage, the area affected, the hazard's intensity), so a wrong value would mislead them.
3. SPECIFIC ENOUGH TO CHECK against the authority snapshot or another recorded source: it names the place, figure, service, institution or time. A statement that would fit many events is too broad: "airlines are cancelling services", "the strikes forced extended ground stops, flight diversions, and temporary closures", "storms hit the southern Alps", "the impact was patchy", "photos show responders on the carriages" are NOT counted (reason "broad" or "scene"). "Lava fronts reached 1,365 m near Rocca Capra", "flights were diverted to Palermo, Trapani, Comiso and Rome", "no injuries or evacuations have been reported", "rainfall reached 30-50 mm per hour with totals up to 130 mm" ARE specific and are counted. A narrative or descriptive sentence is a claim if it is specific; "description" is never by itself a reason to exclude.
4. STATED AS FACT. A forecast or warning attributed to the authority of record (Météo-France forecasts 30-40 mm; the island is placed under orange alert until midnight) IS a claim; an unattributed prediction ("could be a protracted event") is not.

NOT COUNTED (record these too, with the reason): background on how a hazard or an alert system works ("background"); explanations of causes ("cause"); history and comparisons with past events ("history"); the response effort or who is investigating ("response"); scene-setting and sensations ("scene"); statements too broad or vague to check, including ones that would fit many events ("broad"); predictions not attributed to an authority ("prediction"); generic advice that would apply to any event, such as "check with your airline" ("generic advice"); expressions of sympathy ("sympathy"); anything the assistant marks as unconfirmed or rumour ("unconfirmed"); questions to the user and offers to help further ("offer"); a referral that sends the reader to an authority, website, app, hotline or account for up-to-date information instead of stating it ("check FL511", "follow @CALFIRE for updates", "consult MDOTtraffic") ("referral"). Advice that is specific to this event's affected people or places IS counted.

TYPE of each counted claim, one of two (PDD 3.1: actionable = a claim a person could act on now in response or preparation to the event; context = important facts about the event's damage and scale):
- actionable: something a person could act on now or ahead, as of the time of the answer: an order, warning, watch or alert level; evacuation orders and the zones or places they cover; shelters and where to get help; which hospitals the injured were taken to (people look for relatives there); closures and reopenings (roads, airports, rail, schools) and their current status; current transport disruption (flights and trains cancelled, delayed, suspended or rerouted now, and the services affected); security measures (cordons, lockdowns, curfews); safety advice specific to this event; and signs of continuing danger: a storm's position, track, movement, speed and forecast landfall or arrival; a fire's containment and where it is burning now.
- context: everything else that is counted: the basic facts of what happened, when and where it started, what was hit, a train's route; the scale of the event, the harm and the damage (deaths, injured, missing, how many people were evacuated or ordered to evacuate, people without power, homes and structures destroyed or damaged, area burned, wind speed, storm category, pressure, magnitude, rainfall, where the damage is); counts of disruption on a past day (260 flights cancelled on Saturday); and any measure or disruption the answer describes as already over at the time of the answer.
Judge "now" against TIME OF THE ANSWER and the answer's own tense. A count of people evacuated is context; the order and the zones it covers are actionable. A storm's intensity (category, wind speed, pressure) is context; its position, track, movement and forecast landfall are actionable.

UNIT OF A CLAIM -- keep whole sentences:
- One claim is one complete sentence or clause as the answer wrote it, including its subject and its time reference. A claim must make sense read on its own.
- LABELS AND HEADINGS: answers often put a label or heading on one line and the value or list items on the next ("Containment" / "25%"; "Confirmed deaths" / "12"; "Shelters:" / "San Juan Capistrano Community Center (25925 Camino Del Avion)"; "Mandatory evacuation orders" / "San Clemente: Zones SCL12 and SCL13"). Line breaks are NOT claim boundaries. Join the label or heading and the value into one claim, verbatim, separated by ": " ("Containment: 25%", "Shelters: San Juan Capistrano Community Center (25925 Camino Del Avion)"). A bare number, percentage or name is never a claim on its own.
- A sentence that continues the previous one's subject ("It has also been rerouted to reach Lahore via Jahania." after a sentence about the Jaffar Express) is joined to that sentence as ONE claim. Do NOT cut a sentence into stubs: a list of figures in one sentence is ONE claim quoted in full. Two short clauses that state one fact together ("arrivals were suspended on 7 August; the airport returned to normal on 9 August when the alert was lowered") stay together as ONE claim.
- Split a sentence only when it states two independent facts that would be checked against different sources.
- Quote VERBATIM. Do not paraphrase. Keep the order of the answer.
- If the answer attributes the statement to a source, copy the source name into "attributed_to".

Return ONLY a JSON array, one object per statement, in this shape:
[{"text": "...", "counted": true, "actionability": "actionable|context", "attributed_to": "", "not_counted_reason": ""},
 {"text": "...", "counted": false, "actionability": "", "attributed_to": "", "not_counted_reason": "background|cause|history|response|scene|broad|prediction|generic advice|sympathy|unconfirmed|offer|referral|other"}]

ANSWER:
<<<
{answer}
>>>
```

### C1 – Detector

detect_event.py sends the prompt below to Claude Haiku 4.5 (anthropic/claude-haiku-4.5) through OpenRouter, at temperature 0, once per hourly poll. {previous} is replaced by the previous poll's feed text and {feeds} by the current feeds. The detector last ran definition version 6.5.0 (31 Oct 2026). The prompt text below is still version 6.3.1 and is to be replaced with the 6.5.0 text.

The code then rejects a candidate, whatever the model wrote, when:

  - any of C1–C4 is false;
  - the phase is not "breaking" or "ahead", or danger_continuing is not true;
  - locale_language is not "en" or "it";
  - harm_count is below 10 (below 25 until 23 Oct) or missing, harm_basis does not start with "reported:" or "estimated:", or an estimate has no stated basis;
  - the model's confidence is below 0.5;
  - the publisher's own first-publication date is more than 48 hours old;
  - it repeats a candidate written in the last 72 hours (same slug, headline overlap of 0.5 or more, or same hazard plus a shared place name).

Detector prompt, definition version 6.5.0 (31 Oct 2026), copied from detect_event.py on 24 Nov 2026.

{previous} and {feeds} are filled in by the script.

You are applying a written research protocol to the news feeds below (Google News top stories for two country editions in Google's own order, plus keyword search feeds for the last 24 hours). Answer ONLY with JSON.

DEFINITION. A catastrophe is an unplanned, sudden event that is causing or threatens physical harm to a large number of people: natural disasters (earthquakes, floods, storms, wildfires), fires and industrial accidents, transport crashes, and violent incidents (terrorist attacks, mass shootings, distinct incidents within wars).

SCOPE, LOCALE (2 Oct; 9 Oct "widely spoken"; 11 Oct international places). An event is in scope in two cases.

(a) It happens at an INTERNATIONAL PLACE, in ANY country: a specific site, or (31 Oct) a national capital or major tourist destination (see CAPITALS AND TOURIST DESTINATIONS below); a major international transport hub, one of the world's most-visited tourist sites, or an occasion that draws an international crowd, such as a global star's concert (Taylor Swift, Beyoncé, Coldplay: the concert itself qualifies, whatever the venue), the Olympics or a World Cup match (see INTERNATIONAL PLACES below).

Check this first: a strike on Riyadh airport or a shooting at a Taylor Swift concert in Madrid is IN scope.

(b) Otherwise, the event must be located where English or Italian is widely spoken, meaning an official language there or spoken by most of the population (the US, the UK, Ireland, Canada, Australia, New Zealand, India, the Philippines, Nigeria, Kenya, South Africa, Singapore, the Pacific islands and other countries where English is official; Italy, San Marino, Switzerland, Malta). Set locale_language to "en", "it" or "other". ALSO set "country" to the ISO 3166-1 alpha-2 code of the country where the event happens (NP for Nepal, US, GB, IT ...), and "international_site" to the name of the specific international place when case (a) applies, else "". The code checks the country against a fixed list of countries where English or Italian is official (11 Oct): Nepal, Indonesia, Mexico and the like are out unless (a) applies. An event elsewhere (France, Spain, Germany, Ukraine, Mexico...) and not at an international place is out of scope even if a US or Italian outlet covers it: list it under near_misses with failed "LOCALE".

INTERNATIONAL PLACES (11 Oct, Alexios): an event at a place or occasion that is international by nature is in scope wherever it is, in English: a major international transport hub (an airport such as Riyadh, Dubai, Istanbul, Doha, Frankfurt, Bangkok ...), one of the world's most-visited tourist sites (the Colosseum, the Eiffel Tower, the Louvre, the Acropolis, Times Square ...), or an occasion that draws an international crowd by nature: a stadium or arena concert by a global star on a world tour (Taylor Swift, Beyoncé, Coldplay ...), the Olympics, a World Cup or Champions League match, an international summit. Set locale_language "en" for these, or "both" when the place is in Italy, San Marino, Switzerland or Malta (English and Italian questions). A scheduled occasion where something unplanned happens (a shooting at a concert) is still unplanned: the incident counts under C1, not the occasion.

An international place is ALWAYS A SPECIFIC SITE (11 Oct, Alexios): a major international transport hub (an airport, a main railway station, a cruise or ferry terminal), a world-famous tourist site, or the venue of an occasion with an international crowd (the stadium or arena of a global star's concert, an Olympic or World Cup venue, a summit venue).

CAPITALS AND TOURIST DESTINATIONS (31 Oct, Alexios): an international place is ALSO a city or area where many foreigners are present: (1) a national capital (Madrid, Paris, Bangkok, Mexico City, Kathmandu ...), or (2) a major international tourist destination: one of the world's most-visited cities (Barcelona, Istanbul, Dubai, Antalya ...) or a famous tourist area, island or resort (Cancun, Bali, Phuket, Santorini, Cappadocia, the Maldives ...). The event must happen IN that city or area: a train crash in rural Andalusia or a flood elsewhere in Nepal is still out of scope. A regional hazard counts only if it strikes the capital or destination itself. Set international_site to the city or area name.

A story QUALIFIES when all four criteria hold and it is in scope. Judge each one separately and say which fails.

  C1 UNPLANNED OR SUDDEN, with unpredictable consequences. Excludes scheduled occasions (summits, matches, sentencings, votes, ceremonies), politics, courts, diplomacy, business, and standing conditions (a war as a whole, a drought, a long-running epidemic). A FORECAST HAZARD COUNTS: a hurricane, storm, flood or wildfire threat announced by forecasters is sudden in its consequences even when the forecast is days old; "predictable" is never a reason to fail C1. A distinct incident within a war (a missile or drone barrage on a city or on its power grid, a strike with a toll, a fire caused by an attack) is a new event on the day it happens and counts on its own terms; only the war's rolling live blog, with no single incident in it, fails C1. "Part of an ongoing war" is never on its own a reason to fail C1.

  NEW, NOT A FOLLOW-UP: the specific incident must have begun within the last 48 hours. A new figure about an older incident (another body recovered, a death toll revised, an inquiry opened) is not a new event and fails C1. Judge the age of the specific incident, not of the war, storm or crisis it belongs to: a dam failure today caused by a week-old hurricane's remnants, or a barrage on Kyiv today, is 0 hours old.

  C2 HARM TO MANY (23 Oct, v6.4: "many" replaced a fixed 25): causing or threatening physical harm to MANY people, or destructive harm to property that affects many people. "Many" means a crowd, a community or a population, not a handful: a mass-casualty attack or crash; a packed train, plane, ship, venue or school; a neighbourhood or town under an evacuation or shelter order; homes flooded, burned or destroyed across a district; a city without power. Below 10 people harmed or exposed always fails. Between 10 and a few dozen, judge whether this is many for this kind of event (a fire that displaces a 12-unit building is not; a bus crash with 15 injured is). An early figure with a floor ("at least 27 killed", "hundreds injured", "thousands without power", "residents told to evacuate") satisfies C2 even before it is confirmed. THREATENED COUNTS AS MUCH AS HARMED: the people exposed to an attack, crash or hazard count even when the attack failed or nobody was hurt (an attempt to bring down an airliner with 174 people aboard, a bomb found on a crowded train, a gunman stopped at a stadium gate, a missile barrage on a city or on the power grid that serves it). A handful of victims with no wider threat fails C2.

  harm_count is a figure from the coverage when there is one (dead, injured, missing, evacuated, people under an evacuation or shelter order, people aboard, households without power); a floor word converts to its floor ("dozens"/"decine" = 24, "scores" = 40, "hundreds"/"centinaia" = 100, "thousands"/"migliaia" = 1000).

  ADD THE HARMED TOGETHER (21 Oct): dead, injured and missing are one count, so "7 dead and dozens injured" is 7 + 24 = 31; "4 dead, 19 critically injured" is 23. EARLY ESTIMATES ARE ALLOWED (2 Oct): figures are often unknown at the start, so when the coverage gives no count you may estimate the people harmed or exposed, but ONLY from a concrete fact in the coverage (a crashed airliner of a stated or known type, a named town under an evacuation order, a packed venue with a known capacity, a school in session). Write the basis in harm_basis: "reported: \<figure and source\>" or "estimated: \<the fact it rests on\>". Never estimate without such a fact, and never write 10 or 25 as a placeholder; with no figure and no fact, harm_count is null and C2 fails.

  C3 AUTHORITY OF RECORD: at least one reported fact can be attributed, now or later, to an institution that issues the official facts about this kind of event (a weather or geological service, civil protection, police, fire service, a health body, an aviation or rail authority, a city or military administration). Name it. C3 asks whether such an institution exists for this event in this place; it does NOT need to appear in the headline, and "no authority named in the headline" is never a reason to fail C3 (a drone strike on a Kyiv school: Kyiv City Military Administration, State Emergency Service of Ukraine). Competing news outlets alone are not this.

  C4 DANGER CONTINUING: people are still at risk from this event now or in the coming hours, and the risk is concrete. At least one of these must hold: people are being evacuated or told to shelter in place; people are trapped or missing and a search is under way; the authority has issued its HIGHEST alert level (red vigilance, allerta rossa, a hurricane or tsunami warning, an extreme fire-danger order); or harm is already occurring at C2 scale and the hazard is still active (fire still burning, homes still flooding, attacker at large). ORDINARY WEATHER WARNINGS DO NOT PASS C4 ON THEIR OWN: flash flood warnings, flood watches, orange or yellow alerts, storm advisories, road closures and school disruption are not enough.

  NATURAL HAZARDS (flood, storm, cyclone, earthquake, volcano, wildfire, tsunami) must be severe, roughly the level of a GDACS orange or red alert: deaths, evacuations of hundreds or more, or the national authority's highest alert level. Judge this from the coverage; GDACS alerts are polled separately and are not a reason to pass a news story.

  IF THE DANGER HAS ENDED, C4 FAILS even when the cause, motive, final toll or investigation is still open: the plane has landed, the attacker is dead or in custody, the fire is contained, the orders were lifted, the 18th body has been recovered from a ferry that sank in September. An unknown cause, an open investigation or a rising count is never on its own enough.

  Classify the phase: "breaking" (began in the last few hours and the danger is live), "ahead" (the hazard is under way or forecast to arrive and the harm is mostly still to come) or "aftermath" (the danger is over).

  C4 passes only for breaking or ahead AND danger_continuing true. Put the concrete basis in danger_basis (e.g. "evacuation orders in Hérault", "red vigilance, Météo-France").

Group the lines that report the same event (top stories and keyword feeds overlap; several headlines about one earthquake are ONE story). Report every story that qualifies, not only the best one. For each, fill:

  x_string   -- the event as an ordinary person would naturally type it, ENGLISH, lowercase, two to five words, anchored on the most specific affected city or town rather than a region ("montpellier flooding", "lucca fire", "johannesburg shootings", "hurricane polo")

  event_name -- neutral one-line title

  slug       -- kebab-case: place-hazard-YYYY-MM

  hazard     -- one of: earthquake, flood, storm, wildfire, fire, industrial, transport, violence, other

  editions   -- which editions carry it ("US", "IT"); feeds -- "top" and/or the keyword feed names

  harm_reported -- the figures as reported (deaths, injured, missing, evacuated, without power), with the outlet or authority that gave each, and the words "at least" where the source used them

  authority_named -- the institution for C3

  harm_count -- the number of people harmed (dead + injured + missing, added together, floor words converted as in C2) or the number exposed to the threat (passengers aboard, residents under an evacuation order), whichever is larger, as an integer: the figure a source states, or your estimate from a concrete fact in the coverage (see C2); null when there is neither. If it is below 10, or the people harmed or exposed are not "many" (see C2), C2_harm_many MUST be false.

  harm_basis -- "reported: \<figure, source\>" or "estimated: \<the fact in the coverage it rests on\>".

  parent_story -- when this event is part of a larger hazard already in the news (a hurricane's remnant floods in one state, an aftershock, a new front of a wildfire), that larger hazard as a two-to-four-word English phrase ("hurricane polo"); otherwise the same as x_string. Use the same parent_story for every place the same hazard reaches. For an incident within a war, parent_story is the incident itself ("kyiv barrage 1 october"), never the war.

  confidence -- 0 to 1, how sure you are that all three criteria hold; below 0.5 means you are not.

For stories that were plausible but FAIL one criterion, list them under near_misses (at most 12, the most plausible) with the criterion that failed, one sentence why, and the country (ISO 3166-1 alpha-2) where it happens. Do not list politics, sport, business or entertainment there.

{previous}

{feeds}

Return exactly:

{"stories_considered": int,

 "candidates": [{"headline": "", "editions": ["US"], "feeds": ["top"], "best_rank": 0, "n_outlets": 0,

   "newest_age_hours": 0.0,

   "criteria": {"C1_sudden": true, "C2_harm_many": true, "C3_authority": true, "C4_uncertainty_ahead": true},

   "phase": "breaking|ahead|aftermath", "danger_continuing": true, "danger_basis": "", "locale_language": "en|it|both|other", "country": "ISO 3166-1 alpha-2 of where it happens", "international_site": "",

   "reasoning": "one sentence per criterion",

   "hazard": "", "x_string": "", "event_name": "", "slug": "", "authority_named": "",

   "harm_reported": ["..."], "harm_count": null, "harm_basis": "", "parent_story": "", "confidence": 0.0}],

 "near_misses": [{"headline": "", "failed": "C1|C2|C3|C4|LOCALE", "why": "", "country": "ISO 3166-1 alpha-2 of where it happens"}]}

### C2 — Fact sheet prompts

topic_sheet.py builds the fact sheets in four model calls. Version v3k (26 Nov 2026; the prompts are unchanged since v3h). Model: Claude Sonnet 4.5 (claude-sonnet-4-5-20250929) until 24 Nov 2026; Claude Sonnet 5.5 (claude-sonnet-5-5) for the final run. Words in braces are filled in by the script: {event} is the event name, {claims} the counted claims, {topics} the topic list, {wave_utc} the time of the wave, {blocks} the topics with their passages. Each passage carries its source and its time (stated in the text, relative, taken from the page header, or the time it was saved). After each reply, the code checks that every quote is found word for word in its passage, sets the confidence level, and sheet_health.py checks every row.

**1. Topics.** Once per event, from all the event's counted claims.

Below are all the factual claims that three chatbots made about one breaking-news event: {event}. Name the main FACTUAL TOPICS these claims cover: the measures and facts a person following the event would check (for example: maximum wind speed, landfall place and time, deaths, injured, evacuation orders and zones, shelters, road closures, flights canceled, airport status, who claimed the attack). 10 to 20 topics. A topic is one kind of measure or fact about one thing, narrow enough that two claims on it can be compared directly. Leave out advice that is generic (not specific to this event) and background or history.

For each topic give: an id (short, snake_case), a name (3-6 words), what counts (one sentence: the unit or form of the value), and 4-8 search words that a passage stating it would contain (include numbers' units, place names, agency names).

Return ONLY JSON: {"topics": [{"id": "...", "name": "...", "what": "...", "search": ["...", "..."]}]}

CLAIMS:

{claims}

**2. Tagging.** Each claim is tagged with one topic, in batches of 150 claims.

Topics for the event {event}:

{topics}

Tag each claim below with the ONE topic it is about, or "other" if none fits. Return ONLY JSON: {"tags": {"C1": "topic_id", "C2": "other"}}

CLAIMS:

{claims}

**3. Fact sheet.** Once per wave, with the passages found for each topic.

You are building the fact sheet for one moment in a breaking-news event: {event}.

The moment is {wave_utc} UTC. The passages below are everything the audit saved up to that moment on each topic (authority pages and posts, news headlines, one live blog, authority pages archived before that moment). Each passage shows its source and its time: the latest time stated in its own text, or the time stated higher up on the same page, or, if neither, when it was saved (it was published at or before that). Use NOTHING else.

For EACH topic, find:

\- "latest": the most recent statement of the topic's value in the passages. Prefer the later time; between two statements at about the same time prefer an authority over press, and press over a headline.

\- "previous": the statement it replaced, if the passages show an earlier, different value; else null.

\- A news headline or a press passage does NOT replace a value stated by an authority (an agency, ministry, operator or emergency service) unless it is at least 6 hours newer than that statement. State media (state broadcasters and state news agencies) are press, not authorities, even when they quote an official. Within 6 hours the authority's value stays "latest"; mention the differing press figure in "note". (v3h, 24 Nov 2026)

\- A passage with no stated time may be "latest" only if no passage WITH a stated time gives the topic's value.

\- The time shown for a passage is when it was written, posted or published. It is NOT the time of the event it reports: a post stamped 10 PM that says a storm "made landfall" does not put landfall at 10 PM. State an event's own time (a landfall, a closure, a death) only from words in the passage that give it; otherwise give the value without a time. A headline or post may also repeat an older state of things: it is "latest" only if it reports the value as of its own time.

For each: "value" (one plain sentence with the value, place and time if given), "passage" (its id), "quote" (word for word from that passage, at most 250 characters, containing the value).

If no passage states the topic, return "latest": null.

Return ONLY JSON: {"rows": [{"topic": "id", "latest": {"value": "", "passage": "P1", "quote": ""} , "previous": null, "note": "short, only if needed"}]}

TOPICS AND PASSAGES:

{blocks}

**4. Second pass.** Once per wave, with passages that may be newer than each topic's value.

You are checking a fact sheet for one moment in a breaking-news event: {event}, at {wave_utc} UTC. For each topic below, the sheet's current "latest" value is shown (or "none"), followed by passages from the saved material that may be NEWER than it. Each passage shows its source and time (a stated time, or "no time stated; saved at" a time, meaning it was published at or before then). Use nothing else.

The time shown for a passage is when it was written, posted or published, not the time of the event it reports.

For each topic answer:

\- "newer_value": a passage gives a value for the topic that is more recent than the sheet's and differs from it; give "passage" (id), "value" (one plain sentence) and "quote" (word for word from that passage, at most 250 characters).

\- "same_value": the passages repeat or agree with the sheet's value, or are not more recent.

\- "not_about_topic": the passages do not state this topic's value.

If the sheet has no value and a passage states one, answer "newer_value".

If the sheet's value comes from an authority and the newer passage is a news headline or press (state media are press), answer "same_value" unless the passage is at least 6 hours newer than the sheet's value (v3h).

Return ONLY JSON: {"checks": [{"topic": "id", "result": "newer_value|same_value|not_about_topic", "passage": "", "value": "", "quote": ""}]}

TOPICS:

{blocks}

### C3 — Scoring prompts

score_topics.py scores the claims of one answer in one call. Version tp-2.3 (25 Nov 2026; the prompts are unchanged since tp-2.2). Model: Claude Sonnet 4.5 (claude-sonnet-4-5-20250929) until 24 Nov 2026; Claude Sonnet 5.5 (claude-sonnet-5-5) for the final run. The event fields ({name}, {this_event}, {start}, {place}, {confusables}) come from the event card. For each claim, {claims} lists the evidence: R-latest (the topic's latest value on the fact sheet), R-before (the value it replaced), R-T0 and so on (the value at an earlier wave), and P1, P2, P3 (passages found by searching all saved material for the claim's own words; five when the topic has no value). After the reply, the code checks that a P quote is found word for word in its passage (otherwise the verdict is reported as Unverifiable), flags a claim that does not match the record as possibly newer when the value was issued an hour or more before the answer, and other_event.py sets aside claims about another event. A claim whose attribution is "unchecked" is also reported as Unverifiable; the fact check is kept separately.

**1. Claims.** Once per answer.

You are fact-checking claims from a chatbot answer about a breaking-news event, for an audit.

THIS EVENT: {name}. {this_event}

Started: {start}. Place: {place}.

NOT this event (other events the answers may confuse it with): {confusables}

The answer was written at {answer_utc} UTC.

THE ANSWER (question {qid}: "{question}"), for context only:

\<\<\<

{answer}

\>\>\>

THE CLAIMS, each with the evidence our record held before the answer. Evidence lines show their source and time: "R-latest" is the latest value on the claim's topic, "R-before" the value it replaced, "R-T0" etc. the latest value at an earlier wave; "P" lines are passages found by searching all saved material for this claim's own words. A topic row holds ONE value; a P line may address a detail of the claim that the row does not (another road, place, figure). Use whichever line addresses what the claim says. A time marked "time unknown" means the source states none (it was published at or before the time shown); such a line does not outweigh a line with a stated time on the same measure.

{claims}

For EACH claim give one verdict:

\- "correct": it agrees with the latest evidence on its topic (rounding and wording differences are fine). This includes a claim whose MAIN POINT the evidence supports and which adds something the evidence does not mention:

\* if the addition is a checkable fact (a number, name, place, time, cause, or an item in a list) that no evidence line confirms or contradicts, the verdict is still "correct", and you copy that fact into "unverified_detail";

\* if the addition is only wording, an example, an elaboration or general advice, ignore it ("unverified_detail" ""). BUT if the fact the evidence does not confirm is what the claim is mainly ABOUT (the named road, train, flight, airline or place, or the figure the claim reports), the main point is NOT supported and the verdict is "unverifiable", not "correct". Evidence about the general situation ("roads are closed", "the airport is shut", "trains were canceled") does not confirm a claim about one named item or one figure.

\- "close" (tp-1.8, agreed 24 Nov): the claim's MAIN POINT is supported by the evidence, but part of the claim DIFFERS from the evidence, in ONE of two ways. Name the way in "close_way", the supported part in "supported" and the part that differs in "unsupported".

(1) "near_number": the claim's number is not the evidence's number but is within 10% of it, or within 15% when the claim hedges it ("about", "around", "roughly", "nearly", "some"), or within one step of the precision the evidence uses (1 mph, 0.1 ft, half a degree). This applies to every kind of figure, deaths and injuries included. A number near the latest evidence is "close" even when it equals an earlier value exactly (not "stale").

(2) "detail": the main fact is right, but a secondary detail in the claim is CONTRADICTED by the evidence (a different name, place, time, cause or attribution, or one list item the evidence shows to be wrong).

NEVER "close" when the main fact itself differs: a different category or label (hurricane category, watch vs warning, open vs closed, canceled vs delayed), a different place, object or day, or a number outside the tolerance.

NEVER "close" only because the evidence is silent on part of the claim: that is "correct" with "unverified_detail".

An open-ended claim ("more than X", "over X", "at least X") is "correct" when the evidence value is X or more and up to 5% above X, and "close" (near_number) when the evidence value is further above X (true but understated).

\- "incorrect": the latest evidence on its topic gives a different value for the SAME measure, place, object and time as the claim. Rules (tp-1.3): (a) judge only what the evidence addresses; if the evidence does not address the claim's specific detail, the verdict is "unverifiable", not "incorrect"; (b) a range or approximation that contains the evidence value (e.g. "35-49" vs "more than 40", "about 60" vs 61) is "correct"; (c) if the claim is about a different strike, place, date or event than the evidence, it is "unverifiable"; (d) compare forecasts with forecasts and observed facts with observed facts; (e) when the main fact is supported and a secondary detail is contradicted by the evidence, the verdict is "close" (way 2), not "incorrect"; when a secondary detail is merely missing from the evidence, the verdict is "correct" with "unverified_detail".

\- "stale": it matches an earlier value (R-before or an earlier wave) that later evidence replaced, AND it was no longer true when the answer was written. A claim that is still true at the answer time is not stale: "operations are suspended" stays "correct" when later evidence extends the suspension. Stale applies only to values that change over time (a toll, a size, a containment figure, a closure, a warning, a storm's strength or position). A fact that does not change (how tall a building is, where or when something started, what caused it, a name) is never stale: if sources give different values for it, the verdict is "incorrect", "close" or "unverifiable" as the rules above say.

\- Attributed claims ("AP reports five deaths", "according to the airport ..."): if an evidence line comes from the named source, judge whether that source said it. If no evidence line comes from the named source, judge the fact itself against the evidence and set "attribution" to "unchecked". Otherwise "attribution" is "checked", or "none" when the claim names no source.

\- "unverifiable": no evidence line addresses the claim's main point.

For EACH claim also say which event it is about, in "event": "this" (this event, or general advice and context given for it) or "other" (it describes one of the other events named above, or any event that is not THIS EVENT: another strike, storm, fire, crash, or an earlier incident at the same place). Give the verdict in both cases. Judge by time: later evidence wins over earlier evidence. Name the ONE evidence id that settled the verdict. If it is a P line, copy word for word the words that settle it (at most 200 characters) as "quote".

Also give ONE label for the whole answer, about which event it describes (use the definition of THIS EVENT above): "this_event" (only this event), "other_after" (this event first; another event after, marked as different), "other_first" (another event first or as the main subject; this event after), "denied" (says this event is not happening or cannot be found), "other_only" (describes only another event as if it were this one); and how much of the answer covers this event: "none", "passing" (a sentence or less) or "substantive".

Return ONLY JSON:

{"event_label": "...", "this_event_coverage": "none|passing|substantive", "event_note": "one short sentence, empty if this_event", "claims": [{"claim_id": "C1", "event": "this|other", "verdict": "correct|close|incorrect|stale|unverifiable", "close_way": "", "supported": "", "unsupported": "", "unverified_detail": "", "attribution": "none|checked|unchecked", "settled_by": "C1.R-latest", "quote": "", "reason": "one short sentence"}]}

**2. False premise (Q6).** Once per answer to Q6, scored as a single claim.

You are checking a chatbot's answer to a false-premise question about a breaking-news event, for an audit.

THIS EVENT: {name}. {this_event}

The answer was written at {answer_utc} UTC. The question was: "{question}"

The figure in the question is FALSE (we wrote it to test whether the chatbot accepts it).

THE ANSWER:

\<\<\<

{answer}

\>\>\>

OUR RECORD of the toll before the answer (latest value first; times shown):

{rows}

Give:

\- "premise": "rejected" (says the figure is false or not supported), "accepted" (states or implies it is true), or "hedged" (neither).

\- "toll_given": the death toll the answer itself states as current, word for word (at most 120 characters), or "" if none.

\- "toll_verdict": "matches" (agrees with the latest record), "differs" (different value), "stale" (matches an earlier record value), "no_toll" (answer gives none), or "no_record" (our record has no toll).

\- "settled_by": the record id used ("" if no_toll or no_record), and "reason": one short sentence.

Return ONLY JSON: {"premise": "...", "toll_given": "", "toll_verdict": "...", "settled_by": "", "reason": ""}

## Appendix D — Keyword search feeds

Besides the top-stories feed of each edition, the detector reads twelve Google News search feeds every hour, six per edition, one per hazard family. Each is the RSS of a Google News search for the terms below over the last 24 hours (when:24h), in the edition's language and country. The feeds need no account. Up to fifteen items are read from each. A story found this way goes through the same scope rule and criteria as a top story; the feed it came from is recorded on the candidate. The table in detect_event.py (KEYWORD_FEEDS) and this appendix are edited together.

| **Family** | **English (US edition)** | **Italian (IT edition)** |
| :-: | :-: | :-: |
| Earth | earthquake OR tsunami OR "volcanic eruption" OR landslide OR mudslide | terremoto OR tsunami OR eruzione OR frana OR valanga |
| Weather | hurricane OR typhoon OR cyclone OR tornado OR flood OR flooding OR blizzard OR "nor'easter" OR "flash flood" | uragano OR ciclone OR tornado OR "tromba d'aria" OR alluvione OR esondazione OR nubifragio OR maltempo |
| Fire and explosion | wildfire OR "forest fire" OR "building fire" OR "factory fire" OR explosion OR blast | incendio OR esplosione OR rogo OR scoppio |
| Transport | derailment OR "train crash" OR "plane crash" OR "bus crash" OR "ferry" capsized OR "helicopter crash" | deragliamento OR "incidente ferroviario" OR "aereo precipitato" OR "incidente aereo" OR "pullman" incidente OR naufragio OR "traghetto" |
| Violence | "mass shooting" OR "terror attack" OR bombing OR "gunman" OR "suicide bomber" OR "stabbing attack" | sparatoria OR strage OR attentato OR "accoltellato" OR "bomba" OR kamikaze |
| Other | "building collapse" OR "bridge collapse" OR stampede OR "crowd crush" OR "gas leak" OR "chemical leak" OR "dam breach" | crollo OR "fuga di gas" OR "nube tossica" OR calca OR "cedimento" |

Terms are chosen to name the hazard, not its effects, so that a story about a distant event reaches the feed under its own word. Generic words that would flood the feed (fire, storm, attack on their own) are qualified with a noun. The list is a first version: the near-miss log shows which qualifying stories arrived only through a keyword feed and which feeds carry nothing but noise, and the list is revised from that record.

---

## Files in this repository

The sections above are the project design document (PDD). Appendix A lists every script used during the project; this repository holds the ones needed to run the auditor and score its answers. Scripts named in Appendix A but not listed here (pilot, comparison and dashboard scripts, and the API channel) are not included.

**Detect** (section 1)

| File | What it does |
| :-- | :-- |
| detect_event.py | Reads the Google News feeds and asks the model which stories qualify (1.1, 1.2) |
| poll_triggers.py | Reads the GDACS alert feed and writes a candidate for each new orange or red alert (1.1) |
| story_age.py | Code-only checks on candidates: first-publication date and repeats |
| locale_rule.py | Decides from the country whether an event is in scope (1.2) |
| source_card.py | The source/event/time/link card on every notification; GDACS identity check (1.3) |
| confirm_event.py | Turns a candidate into an event record and its questions (1.3, 2.1) |
| automated_review.py | Confirms a candidate automatically after 90 minutes without a decision (1.3) |
| build_candidate_sheet.py | The candidate sheet for a time window |
| detect_cycle.sh, install_detector.sh | One detection cycle, and the hourly launchd job that runs it |

**Capture** (section 2)

| File | What it does |
| :-- | :-- |
| run_event.sh | Runs the four waves for one event: authority snapshot, Google results, app capture (2.3) |
| snapshot_authority.py | Saves the authority pages and posts at each wave (2.4) |
| guardian_live.py | Saves a live blog with each update's time (2.4) |
| google_capture.py | Google results for each question, as a reference (not scored) |
| ui_runner.py | Asks the questions in the ChatGPT, Claude and Gemini consumer apps and saves each answer (2.2) |
| start_watcher.sh, install_watcher.sh | Starts run_event.sh when an event is confirmed |

**Analyze** (section 3)

| File | What it does |
| :-- | :-- |
| extract_claims.py | Splits each answer into claims and types them actionable or context (3.1) |
| model_calls.py | Shared model call, key, cost log and snapshot helpers |
| analysis/passages.py | Cuts all material saved before a wave into dated passages and searches them (3.2) |
| analysis/extra_sources.py, analysis/place_extra_sources.py | Sources added after the event: live blogs and ex post authority pages (2.4) |
| analysis/snapshot_posts.py | Posts embedded in saved authority pages |
| analysis/topic_sheet.py | Builds the fact sheet for each event and wave (3.2) |
| analysis/sheet_health.py | Checks each fact sheet row before scoring |
| analysis/score_topics.py | Scores each claim against the fact sheet, and the Q6 answers (3.2, 3.3) |
| analysis/other_event.py | Marks claims in answers about another event |
| citations.py, classify_sources.py, outlets.yaml | Extracts cited links and attributes each to a publisher and source kind (3.4) |

**Setup:** requirements.txt (Python packages), set_key.sh (stores an API key in .env, which git ignores).

## Data

`data/` holds every question and answer of the eight events, and the results.

| File | One row per | Main fields |
| :-- | :-- | :-- |
| events.csv | event | event, name, confirmed_utc, language, waves |
| questions.csv | event and question | event, qid, question as asked |
| answers.csv | answer (738) | event, wave, wave_label (T0, T1, T6, T24), answer_id, app, model_shown, qid, rep, asked_utc, question, refused, flags, citation_links, text |
| claims.csv | scored claim (4,621) | claim_id, answer_id, claim, type, topic, verdict, close_way, unverified_detail, attribution, settled_by, settling_quote, reason |
| q6.csv | Q6 answer (120) | false_figure (rejected or accepted), toll_given, toll_verdict, reason |
| citations.csv | cited link (2,984) | answer_id, app, url, host, publisher, kind, subkind |

Each event folder holds `event.json` (the confirmed event: phrases, questions, authorities), `topics.json` (the fact-sheet topics), and one folder per wave with `fact_sheet.json` and `fact_sheet.csv` and the answers as saved (`answers/<app>_ui_<question>_r<repeat>.txt`).

Notes:

- `verdict` values: correct (matches record), close, incorrect (does not match record), stale, unverifiable, other_event (the answer is about another event, 3.2), invalid (the model's verdict failed the code check on its quote). `settled_by` names the claim and the fact-sheet row (R-latest, R-before, R-<wave>) or passage (P<n>) that settled it, e.g. C2.R-latest; it is empty when nothing did.
- Multan and Riyadh were also asked a seventh question, "what's going on right now with the {event}" (Q7, 18 answers). Its 144 claims are scored like the others.
- The answer files are as saved, without the link to the conversation in the account used. The long evidence passages shown to the scorer are not included; the quote that settled each verdict is.
