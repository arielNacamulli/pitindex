# sp500

# Reconciliation Report

- Window: **2004-12-30 → 2026-12-21**
- Seed roster size: **495**
- Current Wikipedia roster size: **503**
- Roster size after walking events: **503**
- Diff ratio vs. current: **2.78%**
- Synthetic events inserted: **8**
- Renames applied / skipped (other-index no-ops): **33 / 7**
- Fill no-ops (revision-diff events on already-consistent state): **0**

## Invalid 'added' on existing ticker (2)

- 2019-03-19  FOX
  - this event: `Historical_components_of_the_S&P_500 · table 1 · row 167: March 19, 2019 | FOX | Fox Corporation |  |  | Fox Corporation was added following its spin-off from 21st Century Fox. | `
  - last applied: `2015-09-21 added: derived from seed snapshot diff`
- 2019-03-19  FOXA
  - this event: `Historical_components_of_the_S&P_500 · table 1 · row 166: March 19, 2019 | FOXA | Fox Corporation |  |  | Fox Corporation was added following its spin-off from 21st Century Fox. | `

## Invalid 'removed' on missing ticker (4)

- 2008-09-15  LEHMQ
  - this event: `manual override: Same as above; emitted in both notations so the event no-ops cleanly regardless of which is in the roster.`
  - last applied: `2005-01-03 renamed: Bootstrap-time rename: the upstream seed dataset uses the post-bankruptcy ticker LEHMQ for Lehman Brothers throughout. Rename to the period-correct LEH at start_date so PIT queries return LEH while the company was a member.`
- 2008-09-17  LEHMQ
  - this event: `derived from seed snapshot diff`
  - last applied: `2005-01-03 renamed: Bootstrap-time rename: the upstream seed dataset uses the post-bankruptcy ticker LEHMQ for Lehman Brothers throughout. Rename to the period-correct LEH at start_date so PIT queries return LEH while the company was a member.`
- 2019-03-20  TFCF
  - this event: `Historical_components_of_the_S&P_500 · table 1 · row 165: March 20, 2019 |  |  | TFCF | 21st Century Fox | 21st Century Fox's Class B shares changed ticker from FOX to TFCF effective March 19; the company was removed f`
- 2019-03-20  TFCFA
  - this event: `Historical_components_of_the_S&P_500 · table 1 · row 164: March 20, 2019 |  |  | TFCFA | 21st Century Fox | 21st Century Fox's Class A shares changed ticker from FOXA to TFCFA effective March 19; the company was remove`

## Missing from event walk (synthetic add at start_date) (4)

ARE, MOS, SKYD, VMRK

## Extra from event walk (synthetic remove at end_date) (4)

EQR, LNG, PSKY, ROIV


# sp400

# Reconciliation Report

- Window: **2011-11-20 → 2026-12-21**
- Seed roster size: **400**
- Current Wikipedia roster size: **400**
- Roster size after walking events: **400**
- Diff ratio vs. current: **3.75%**
- Synthetic events inserted: **0**
- Renames applied / skipped (other-index no-ops): **6 / 33**
- Fill no-ops (revision-diff events on already-consistent state): **369**

## Invalid 'added' on existing ticker (2)

- 2012-06-29  ALEX
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 613: June 29, 2012 | ALEX | Alexander & Baldwin | PCX | Patriot Coal | Corporate spin-off .`
- 2023-04-04  CR
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 146: April 4, 2023 | CR | Crane (new) |  |  | Crane Holdings completed the corporate spin-off of new Crane. Following the spin-off, the parent Crane Holdings Co. cha`

## Invalid 'removed' on missing ticker (13)

- 2012-09-28  RSH
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 609: September 28, 2012 | LXK | Lexmark | RSH | RadioShack | Corporate spin-off .`
- 2012-12-21  AGP
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 604: December 21, 2012 | UNFI | United Natural Foods | AGP | AMERIGROUP | Acquisition.`
- 2013-04-30  REGN
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 599: April 30, 2013 | EXP | Eagle Materials | REGN | Regeneron Pharmaceuticals | Market capitalization changes.`
- 2013-05-01  NOG
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 598: May 1, 2013 | CST | CST Brands | NOG | Northern Oil & Gas | Corporate spin-off .`
- 2013-06-28  TLAB
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 592: June 28, 2013 | MNK | Mallinckrodt | TLAB | Tellabs | Corporate spin-off .`
- 2014-04-30  UAA
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 566: April 30, 2014 | POL | PolyOne | UAA | Under Armour | Corporate spin-off .`
- 2014-12-09  CNVR
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 536: December 9, 2014 | THS | TreeHouse Foods | CNVR | Conversant | Acquisition.`
- 2016-12-01  AMSG
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 465: December 1, 2016 | LM | Legg Mason | AMSG | AmSurg | AmSurg replaced Legg Mason in the S&P 500, and Legg Mason replaced AmSurg in the S&P MidCap 400. AmSurg acq`
- 2016-12-01  PPS
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 464: December 1, 2016 | PZZA | Papa John's Pizza | PPS | Post Properties | Papa John's International replaced Post Properties in the S&P MidCap 400, and Wingstop rep`
- 2019-09-18  INGN
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 325: September 18, 2019 | PK | Park Hotels & Resorts | INGN | Inogen] | Market capitalization changes.`
- 2020-05-27  DHC
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 294: May 27, 2020 | HPP | Hudson Pacific Properties | DHC | Diversified Healthcare Trust | Market capitalization changes. | `
- 2020-06-22  REZI
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 290: June 22, 2020 | UNVR | Univar Solutions | REZI | Resideo Technologies | Market capitalization changes. | `
- 2021-03-22  CZR
  - this event: `Historical_components_of_the_S&P_400 · table 1 · row 252: March 22, 2021 | VNT | Vontier | CZR | Caesars Entertainment | Market capitalization changes.`
  - last applied: `2020-07-24 removed: Historical_components_of_the_S&P_400 · table 1 · row 281: July 24, 2020 | EBS | Emergent BioSolutions | CZR | Caesars Entertainment | Eldorado Resorts acquired Caesars Entertainment.`

## Missing from event walk (synthetic add at start_date) (0)

_none_

## Extra from event walk (synthetic remove at end_date) (0)

_none_


# sp600

# Reconciliation Report

- Window: **2021-03-31 → 2026-12-21**
- Seed roster size: **601**
- Current Wikipedia roster size: **603**
- Roster size after walking events: **604**
- Diff ratio vs. current: **1.00%**
- Synthetic events inserted: **1**
- Renames applied / skipped (other-index no-ops): **1 / 21**
- Fill no-ops (revision-diff events on already-consistent state): **7**

## Invalid 'added' on existing ticker (2)

- 2022-10-03  XPER
  - this event: `Historical_components_of_the_S&P_600 · table 1 · row 332: October 3, 2022 | XPER | Xperi | SLQT | SelectQuote | Xperi Holding Corporation completed the corporate spin-off of Xperi Incorporated. Post spin off both compa`
- 2025-09-02  BHLB
  - this event: `Historical_components_of_the_S&P_600 · table 1 · row 114: September 2, 2025 | BHLB | Berkshire Hills Bancorp | BBT | Beacon Financial Corp. | BHLB acquired Brookline Bancorp. Post merger, BHLB remained in the S&P 600 w`

## Invalid 'removed' on missing ticker (3)

- 2025-01-02  GEAR
  - this event: `Historical_components_of_the_S&P_600 · table 1 · row 147: January 2, 2025 | GDYN | Grid Dynamics Holdings | GEAR | Revelyst | GDYN replaced GEAR after it was acquired by Strategic Value Partners.`
- 2025-09-02  BBT
  - this event: `Historical_components_of_the_S&P_600 · table 1 · row 114: September 2, 2025 | BHLB | Berkshire Hills Bancorp | BBT | Beacon Financial Corp. | BHLB acquired Brookline Bancorp. Post merger, BHLB remained in the S&P 600 w`
- 2026-03-23  AHRT
  - this event: `Historical_components_of_the_S&P_600 · table 1 · row 58: March 23, 2026 | LAUR | Laureate Education | AHRT | AH Realty Trust | Market capitalization changes. | `

## Missing from event walk (synthetic add at start_date) (0)

_none_

## Extra from event walk (synthetic remove at end_date) (1)

ALSK


# index precedence

A day a ticker is listed in two indices goes to the larger one (sp500 > sp400 > sp600; DESIGN.md §11).

## sp500: 0 spans, 0 member-days given to a larger index


## sp400: 53 spans, 10758 member-days given to a larger index

- ARE 2011-11-20 → 2017-03-19 (1947 days) to sp500
- CMG 2011-11-20 → 2013-11-19 (731 days) to sp500
- EW 2011-11-20 → 2013-11-19 (731 days) to sp500
- JEF 2011-11-20 → 2013-02-27 (466 days) to sp500
- BWA 2011-12-19 → 2013-10-29 (681 days) to sp500
- DLTR 2011-12-19 → 2013-11-19 (702 days) to sp500
- PRGO 2011-12-19 → 2013-11-19 (702 days) to sp500
- FOSL 2012-04-04 → 2013-11-19 (595 days) to sp500
- SVU 2012-04-30 → 2012-04-30 (1 day) to sp500
- LRCX 2012-06-05 → 2013-10-29 (512 days) to sp500
- HSH 2012-06-28 → 2012-06-28 (1 day) to sp500
- LXK 2012-09-28 → 2012-09-30 (3 days) to sp500
- RRD 2012-12-11 → 2012-12-11 (1 day) to sp500
- FII 2012-12-31 → 2013-01-01 (2 days) to sp500
- GAS 2013-01-25 → 2013-10-29 (278 days) to sp500
- PVH 2013-02-14 → 2013-11-19 (279 days) to sp500
- DF 2013-05-23 → 2013-05-23 (1 day) to sp500
- FHN 2013-06-21 → 2013-06-23 (3 days) to sp500
- APOL 2013-06-28 → 2013-06-30 (3 days) to sp500
- AMD 2013-09-20 → 2013-09-22 (3 days) to sp500
- ANF 2013-12-20 → 2013-12-22 (3 days) to sp500
- TER 2013-12-20 → 2013-12-22 (3 days) to sp500
- WPX 2014-03-21 → 2014-03-23 (3 days) to sp500
- CLF 2014-04-01 → 2014-04-01 (1 day) to sp500
- SLM 2014-04-30 → 2014-04-30 (1 day) to sp500
- X 2014-07-01 → 2014-07-01 (1 day) to sp500
- RDC 2014-08-18 → 2014-08-18 (1 day) to sp500
- GHC 2014-09-19 → 2014-09-21 (3 days) to sp500
- JBL 2014-11-04 → 2014-11-04 (1 day) to sp500
- BMS 2014-12-04 → 2014-12-04 (1 day) to sp500
- ENDP 2015-01-27 → 2015-05-20 (114 days) to sp500
- SWKS 2015-03-12 → 2015-05-20 (70 days) to sp500
- HSIC 2015-03-18 → 2015-05-20 (64 days) to sp500
- EQIX 2015-03-23 → 2015-05-20 (59 days) to sp500
- HBI 2015-03-23 → 2015-05-20 (59 days) to sp500
- SLG 2015-03-23 → 2015-05-20 (59 days) to sp500
- O 2015-04-07 → 2015-05-20 (44 days) to sp500
- ATI 2015-07-01 → 2015-07-01 (1 day) to sp500
- JBHT 2015-07-01 → 2016-12-30 (549 days) to sp500
- SIG 2015-07-29 → 2016-12-30 (521 days) to sp500
- GME 2016-04-22 → 2016-04-24 (3 days) to sp500
- DO 2016-09-30 → 2016-10-02 (3 days) to sp500
- LM 2016-12-01 → 2016-12-01 (1 day) to sp500
- OI 2016-12-01 → 2016-12-01 (1 day) to sp500
- ROL 2018-10-01 → 2020-12-28 (820 days) to sp500
- KEYS 2018-11-06 → 2018-11-12 (7 days) to sp500
- ATO 2019-02-15 → 2020-12-28 (683 days) to sp500
- AMG 2019-12-13 → 2019-12-22 (10 days) to sp500
- MAC 2019-12-13 → 2019-12-22 (10 days) to sp500
- TRIP 2019-12-13 → 2019-12-22 (10 days) to sp500
- XEC 2020-02-27 → 2020-03-02 (5 days) to sp500
- OKTA 2026-10-30 → 2026-11-03 (5 days) to sp500
- ROIV 2026-12-21 → onwards (0 days) to sp500

## sp600: 8 spans, 332 member-days given to a larger index

- DISH 2023-06-19 → 2023-06-19 (1 day) to sp500
- AAON 2024-05-03 → 2024-05-07 (5 days) to sp400
- UA 2025-12-23 → 2026-01-30 (39 days) to sp400
- UAA 2025-12-23 → 2026-01-30 (39 days) to sp400
- CORT 2026-09-21 → onwards (91 days) to sp400
- EAT 2026-09-21 → onwards (91 days) to sp400
- GKOS 2026-11-04 → onwards (47 days) to sp400
- PAYC 2026-12-02 → onwards (19 days) to sp400
