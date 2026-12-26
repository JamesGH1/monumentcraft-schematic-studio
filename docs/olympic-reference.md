# The Olympic class in numbers, for the ship generator

Collected on 2026-12-13 by a Claude Opus 5.5 helper from the pages linked here; no page is copied into this repo. Where sources
disagree, both numbers stand. `app/studio/library/liner.py` says which one it uses.

**Main source:** the 1912 British Wreck Commissioner's Inquiry report (Board of Trade), transcribed
by the Titanic Inquiry Project. It describes *Titanic*, but in 1911–12 the hull and deck levels were
the same on both ships. It gives **official deck heights relative to the waterline, plus sheer at the
bow and stern**.

- Description of the ship: https://www.titanicinquiry.org/BOTInq/BOTReport/botRepTitanic.php ("BOT-desc")
- Decks and accommodation: https://www.titanicinquiry.org/BOTInq/BOTReport/botRepAccomo.php ("BOT-decks")
- Wikipedia: https://en.wikipedia.org/wiki/RMS_Olympic , https://en.wikipedia.org/wiki/Titanic ,
  https://en.wikipedia.org/wiki/Olympic-class_ocean_liner (wikitext fetched 2026-12-13)

**Conventions.** Heights are metres above the **bottom of the keel**, assuming the 34 ft 7 in
draught is measured from the bottom of the keel; the "top of keel" figures differ by only a few cm.
Deck heights are at the side, at the lowest point of the sheer (amidships). "From bow" means from the
stem at deck level. 1 ft = 0.3048 m.

**Confidence:** **H** = primary 1912 document or several sources agree. **M** = one good secondary
source, or derived arithmetic. **L** = estimate, or a source not checked directly.

## 1. Reference table

### Principal dimensions

| Quantity | Value | m | Source | Conf. |
| --- | --- | ---: | --- | :-: |
| Length overall | 882 ft 9 in | 269.06 | Wikipedia (both ships; cites Chirnside 2015 p.34) | H |
| Registered length | 852.5 ft | 259.84 | BOT-desc (Wilding, q.19789) | H |
| Length between perpendiculars | 850 ft | 259.08 | Commonly cited (The Shipbuilder 1911); not re-read | M |
| Breadth (registered / extreme) | 92.5 ft (92 ft 6 in) | 28.19 | BOT-desc; Wikipedia Titanic and class article | H |
| Breadth, Olympic infobox | 92 ft 9 in | 28.27 | Wikipedia RMS Olympic (uncited; differs from the class article) | L |
| Depth, top of keel to top of C-deck beam at lowest sheer | 64 ft 9 in | 19.74 | BOT-desc; class article "keel to side of C deck" | H |
| Depth (Titanic infobox) | 64 ft 6 in | 19.66 | Wikipedia Titanic | M |
| Depth of hold | 59.58 ft | 18.16 | BOT-desc | H |
| Draught (load) | 34 ft 7 in | 10.54 | BOT-desc, Wikipedia | H |
| Boat deck above waterline at the time of the accident | ~60.5 ft | 18.4 | BOT-desc (the ship was lighter than load draught) | H |
| Displacement at 34 ft 7 in | 52,310 tons (Titanic); 52,067 (Olympic infobox) | – | BOT-desc; Wikipedia | H |
| Keel to funnel tops | 175 ft (Wikipedia) **vs ~163 ft 8 in / 165 ft 2 in** (from H&W plans) | 53.3 vs 49.9 / 50.3 | Wikipedia infoboxes (uncited) vs model maker's H&W-plan figures (search summary of titanicconnections.com / model-monkey.com) | **conflict**, see Funnels |
| Keel to mast tops | 205 ft | 62.5 | Wikipedia class article | M |
| Masts | 2, each 155 ft "high" | 47.2 | Wikipedia Titanic | M |

### Deck heights (BOT-desc table "distance from 34 ft 7 in waterline amidships")

| Deck | Above WL amidships | Deck to deck above | Above keel (m) | Extent (BOT) | Conf. |
| --- | ---: | ---: | ---: | --- | :-: |
| Boat deck | +58 ft 0 in | – | **28.22** | ~500 ft; forward end (navigating bridge) **190 ft from bow** | H |
| A (promenade) | +48 ft 6 in | 9 ft 6 in | **25.32** | ~500 ft; house 24–72 ft wide | H |
| B (bridge deck; top of strength hull) | +39 ft 6 in | 9 ft 0 in | **22.58** | 550 ft continuous, plus **125 ft forecastle** and **105 ft poop** at the same level; wells ~50 ft each | H |
| C (shelter; highest deck bow to stern) | +30 ft 6 in | 9 ft 0 in | **19.84** | whole length | H |
| D (saloon) | +20 ft 0 in | 10 ft 6 in (9 ft fwd, 9 ft 6 in aft) | **16.64** | whole length | H |
| E (upper) | +11 ft 0 in | 9 ft 0 in | **13.89** | whole length | H |
| F (middle) | +2 ft 6 in | 8 ft 6 in | **11.30** | whole length | H |
| G (lower) | −5 ft 6 in | 8 ft 0 in | **8.87** | 190 ft forward of boilers, 210 ft aft of machinery | H |
| Orlop | −13 ft 6 in | 8 ft 0 in | **6.43** | same as G (partial); a lower orlop is in the forepeak and No. 1 hold only | H |
| Tank top (inner bottom) | – | – | ~1.52 + keel | "about 5 ft above the top of the keel"; about 9/10 of the length | H |

(The HTML columns for G and orlop are shifted by one row. The values above are the only reading
that fits the "height to next deck" column: F +2'6 − 8'0 = −5'6, and −5'6 − 8'0 = −13'6.)

### Sheer (BOT-desc, second table: height above waterline)

| Deck | Amidships (lowest) | At bow | At stern | Rise at bow | Rise at stern |
| --- | ---: | ---: | ---: | ---: | ---: |
| D | 20 ft 0 in | 33 ft 0 in | 25 ft 0 in | **+13 ft = 3.96 m** | **+5 ft = 1.52 m** |
| E | 11 ft 0 in | 24 ft 0 in | 16 ft 0 in | +13 ft | +5 ft |
| F | 2 ft 6 in | "25 ft 6 in" (transcription; surely 15 ft 6 in) | 7 ft 6 in | +13 ft | +5 ft |
| G (text) | −5 ft 6 in | "about 7 ft 6 in above WL at the bow" | below WL | +13 ft | – |
| C and above (derived) | – | – | – | **+11 ft 6 in = 3.51 m** | **+4 ft = 1.22 m** |

C and above: D–C height tapers from 10 ft 6 in amidships to 9 ft 0 in forward and 9 ft 6 in aft,
"obtained gradually by increasing the sheer of the D deck" (BOT-decks). So the C deck (and the B,
forecastle and poop decks above it) rises 13 − 1.5 = 11.5 ft forward and 5 − 1 = 4 ft aft.
Confidence H for D/E/G; M for the C derivation. The longitudinal position of the lowest point is
only "amidships".

### Superstructure and well decks (fractions of 882.75 ft LOA, from the bow)

| Part | From bow (ft) | Fraction | Source | Conf. |
| --- | --- | --- | --- | :-: |
| Forecastle (B level) | 0–125 | 0–0.142 | BOT-decks | H |
| Forward well (C deck open) | 125–~175 | 0.142–0.198 | BOT-decks "about 50 ft" | H |
| B deck (hull top) | ~175–725 | 0.198–0.821 | BOT-decks 550 ft | H |
| Aft well | ~725–775 | 0.821–0.878 | BOT-decks "about 50 ft" | H |
| Poop (B level), docking bridge above | ~775–880 | 0.878–0.997 | BOT-decks 105 ft (Wikipedia 106 ft) | H |
| C-deck house, full breadth | ~175–625 | 0.198–0.708 | BOT-decks "450 ft long" | H |
| Boat deck / A deck | ~190–690 | 0.215–0.78 | BOT-decks "about 500 ft", bridge 190 ft from bow | M (the aft end is derived) |
| Bridge (wheelhouse) | 190 ft from bow, standing 8 ft above the deck | 0.215 | BOT-decks; Wikipedia Titanic | H / M |
| Titanic A-deck steel screen | forward ~192 ft of A deck | ~0.215–0.43 | BOT-decks | H |

### Funnels

| Quantity | Value | m | Source | Conf. |
| --- | --- | ---: | --- | :-: |
| Number | 4; no. 4 a dummy (ventilation) | – | Wikipedia | H |
| Section | elliptical, 24 ft 6 in (fore–aft) × 19 ft 0 in | semi-axes 3.73 × 2.90 | several secondary sources agree (titanicconnections, titanicology) | M–H |
| Height above the casing | "average about 70 ft" | ~21.3 | search summary (titanicology/titanicconnections); not read directly | L |
| Height above the boat deck | 70 ft (no. 1), 74 ft (nos. 2–3), 73 ft (no. 4) | 21.3 / 22.6 / 22.3 | search summary of titanicconnections.com | L–M |
| Funnel itself (1/200 model from H&W plans) | no. 1: front 18.39 / rear 17.38; nos. 2–3: 19.17 / 18.10; no. 4: 18.77 / 17.78 | – | https://www.model-monkey.com/product-page/1-200-titanic-funnels (×200) | M |
| Black top band | 18 ft 6 in from the top down to the reinforcing band | 5.64 | same page, "H&W drawings indicate" | M |
| Rake | ~9.5° aft (2 in per 12 in), from the H&W rigging plan | – | search summary of a model maker's notes; the front/rear heights above give ~8°, consistent | M |
| Positions from the stem | **not found** | – | read off a profile (The Shipbuilder 1911 plate, or the NMNI H&W plans) | – |
| Stays | 12 per funnel | – | model-monkey page | M |

**How high, then?** Two figures taken from the builder's plans agree with each other (about 50 m above the keel, 70 to 74 ft above
the boat deck), and not with the 175 ft (53.3 m) that Wikipedia gives without a source. The generator starts from 53.3; `funnel_top`
changes it.

### Masts, boats, appendages

| Quantity | Value | Source | Conf. |
| --- | --- | --- | :-: |
| Foremast | on the forecastle, near its aft end (crow's nest) | general knowledge, photos; position not measured | L |
| Mainmast | aft, by the after well/poop; position not measured | general knowledge | L |
| Mast top above keel | 205 ft = 62.5 m | Wikipedia class article | M |
| Lifeboats 1911–12 (both ships) | 14 × 30 ft × 9 ft (9 ft 1 in) × 4 ft; 2 emergency cutters 25 ft 2 in × 7 ft 2 in at the fore end of the boat deck; 4 Engelhardt collapsibles 27 ft 5 in × 8 ft | BOT-decks; Wikipedia Titanic | H |
| Boat groups | per side: forward group of 4 (incl. cutter) + 1 raft beside the officers' house and first-class entrance; gap along the first-class promenade; after group of 4 just forward of the second-class entrance at the aft end of the boat deck; 2 collapsibles on the officers' house roof beside funnel 1 | BOT-decks; Wikipedia Olympic | H |
| Olympic boats after the 1913 refit | 68 (extra davits along the boat deck) | Wikipedia Olympic | H |
| Rudder | 78 ft 8 in high, 15 ft 3 in long | Wikipedia Titanic | M |
| Propellers | 2 three-bladed wings + centre: 4-bladed (Olympic article) vs 3-bladed (Titanic infobox) | Wikipedia | M (debated) |
| Stem | straight, plumb | photos; general knowledge | H |
| Stern | elliptical counter, overhanging the rudder | photos; general knowledge | H |
| Porthole rows | not sourced. Every deck above the waterline can carry one: C, D, E and F amidships (F is only 2 ft 6 in above the WL amidships); G only forward, where sheer lifts it 7 ft 6 in above the WL. Rows follow the deck sheer. | derived from the deck table | L |

## 2. Olympic vs Titanic: differences that change a model's outside

1. **A-deck promenade:** *Titanic* had a steel screen with large sliding windows along the forward
   ~192 ft of A deck on both sides (BOT-decks). *Olympic*'s A deck stayed **open its whole length**
   for her entire career (Wikipedia). This is the most visible difference.
2. **B-deck windows:** *Olympic* (1911–12) had a B-deck promenade, with evenly spaced large openings.
   *Titanic* built cabins there instead (irregular window spacing), plus the two 50 ft private
   promenades of the parlour suites and the Café Parisien. *Olympic* was rebuilt like *Titanic* in
   1912–13 (Wikipedia). So the B-deck band depends on **which year** is modelled.
3. **Lifeboats:** both carried 20 boats (16 davits) in 1911–12; *Olympic* carried **68** after 1913
   (Wikipedia).
4. **Tonnage:** *Titanic* 46,328 GRT vs *Olympic* 45,324 (1911). Not visible, but it's where the
   "largest ship" claim came from.
5. **Beam:** the Olympic infobox says 92 ft 9 in, every other source 92 ft 6 in for both ships;
   *Britannic* was 94 ft. Treat it as 92 ft 6 in.
6. **Later Olympic (1913+, 1919+):** inner skin and higher bulkheads (internal only); oil-fired from
   1919, which changes nothing outside. Wartime dazzle livery 1915–19.
7. Same: hull, deck heights, sheer, funnels, masts, well decks and boat-deck layout in 1911–12.

## 3. Are the plans available, and under what licence?

| Source | What | Access | Licence (as far as found) |
| --- | --- | --- | --- |
| *The Shipbuilder*, Midsummer 1911 special number "Olympic and Titanic" | text and plates: profile, deck plans, sections | contents list: https://encyclopedia-titanica.org/the-shipbuilder-olympic-and-titanic-special-contents.html ; plates: https://www.ggarchives.com/OT/Titanic/25-ImageLibrary/TheShipbuilder-10-Design-SpecialPlates.html , https://www.ggarchives.com/OceanTravel/Titanic/25-Images-DeckPlans.html | Published in 1911, so the work is very probably public domain (US: before 1931; UK: an anonymous/corporate work, 70 years after publication). The **scans** on GG Archives may carry the site's own terms; check before republishing. Also worth searching Wikimedia Commons for scans of the same plates. |
| 1912 British inquiry report | text and the deck/height tables used here | https://www.titanicinquiry.org/BOTInq/BOTReport/botRep01.php | Crown copyright on the 1912 report has expired. The transcription site claims copyright on its pages ("© 1998–2026 Titanic Inquiry Project"), not on the 1912 text. |
| Inquiry exhibit plan (the large longitudinal plan used in court) | full profile | story: https://titanicbelfast.com/Discover/Titanic-Stories/Titanic-s-Longitudinal-Plan/ , https://www.titanicbelfast.com/history-of-titanic/titanic-stories/from-skip-to-saleroom-titanics-plan/ | Privately owned original; no open scan found. |
| Harland & Wolff archive, National Museums NI (Ulster Folk Museum, Cultra) | original builder's plans for Olympic, Titanic, Britannic, recently digitised | https://www.nationalmuseumsni.org/collections/hw-archive ; list: https://cms.nationalmuseumsni.org/sites/default/files/2022-09/Digitised-Olympic-and-Titanic-Ship-Plans.pdf | Online access and appointments are reported; **licence not found**. Fine for reading and measuring for a personal model; ask NMNI before republishing any image. |
| Newcastle University marine collection | "Highlights TITANIC and OLYMPIC" | https://www.ncl.ac.uk/mediav8/engineering/files/Highlights-TITANIC-and-OLYMPIC.pdf | Not checked. |
| Commercial scans | outboard profile and deck plans | Norway Heritage (https://www.norwayheritage.com/p_ship.asp?sh=titan), model-monkey.com (builder's drawing scans) | Paid; terms not shown. |

**Next best step:** take one 1911 *Shipbuilder* profile plate (public domain) and measure the
funnel and mast positions from it in pixels, scaled to 882.75 ft. That closes the remaining "L"
rows (funnel and mast positions, porthole rows, the aft end of A deck).

## 4. Still open

- Funnel and mast positions from the stem: no published number found; measure them from a plate.
- The 850 ft length between perpendiculars wasn't checked against a primary source (it isn't in the
  BOT description, which gives the registered 852.5 ft).
- The titanicconnections funnel pages came back empty, so those funnel heights come from summaries in search
  results. Marked L–M.
