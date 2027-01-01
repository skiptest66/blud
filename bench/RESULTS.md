# Blud measurements

Newest first. Rules: TEAM_RULES.md. Commands: PLAN.md, "Benchmark plan". Everything ran over loopback, and but for
phase 12 on one shared 4-CPU virtual machine: it compares servers with each other and says nothing absolute.

### Phase 13: quiet servers and short connections

`prev` is `origin/main` at `85137c2`, `one` adds the direct send after a quiet turn, `two` adds the read of a new
connection before its poll, `rival` is `pkg/http`, `noring` is `two` on `epoll`. All built with
`blood build bench_app.main --release`. The counts below are this machine's; the stop rules of PLAN.md are decided on
the GitHub runners, which repeat to about 1% where this machine is within 20%. Table A was not run here.

**On the runners both commits miss their rules and are out** (`910d4f3`, run 53216549669, 10 rounds, `blud` is `two`; server on
CPU 0, client on CPU 1; no rate was missed, two runs of `blud` differ by 1.5% or less). CPU per request against `prev`:

| | `one`, 1 connection | `one`, 20000/s | `two`, 5000/s `close` | loads of table A |
|---|---|---|---|---|
| Asked for | -8% | -8% | -15% | not over +5% |
| AMD EPYC 9V74 | -4.8% | -8.3% | -4.9% | within 1% |
| Neoverse-N2 | +3.5% | -4.1% | -1.7% | within 1% |

A system call without a result is cheap there, and what a mostly idle worker saves was not worth a second way to send and a
wake-up that depends on `hup`. The code is in the history, `4aa0a62` and `4a7e8c9`, and was not reviewed. Against `pkg/http` a
connection with one request costs 25% less on both machines (`prev`). At the two loads of Q `epoll` is the cheapest on
x86-64, 13 to 14% below `prev`.

```text
# AMD EPYC 9V74, x86-64
load              name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 1 1             prev         10  18667 [18570-18779]      35423 [35228-35709]              38      0.66  103         27      37-38           58       0.0
1 1 1             one          10  17776 [17694-17903]      36078 [35862-36438]              37      0.64  103         27      37-38           57       0.0
1 1 1             blud         10  17766 [17696-17812]      36038 [35709-36401]              37      0.64  103         27      37-38           58       0.0
1 1 1             blud-again   10  17784 [17580-17865]      36043 [35695-36543]              37      0.64  103         27      37-38           56       0.0
1 1 1             rival        10  20057 [19869-20204]      34082 [26217-34395]              40      0.68  103         28      39-84           70       0.0
1 1 1             noring       10  16210 [16026-16296]      36376 [36048-36679]              37      0.59  103         26      36-38           57       0.0
1 16 1            prev         10  7586 [7573-7613]         130956 [124398-131760]           232     0.99  103         110     230-232         266      0.0
1 16 1            one          10  7596 [7577-7747]         130744 [124578-131210]           232     0.99  103         110     231-277         350      0.0
1 16 1            blud         10  7588 [7576-7613]         131046 [124387-131566]           231     0.99  103         110     230-232         262      0.0
1 16 1            blud-again   10  7594 [7577-7628]         130760 [124928-131432]           232     0.99  103         110     231-233         266      0.0
1 16 1            rival        10  8770 [8757-8783]         113366 [107806-113853]           168     0.99  103         139     167-245         272      0.0
1 16 1            noring       10  7598 [7546-7676]         130307 [125127-131990]           224     0.99  103         105     220-236         306      0.0
1 256 1           prev         10  7598 [7580-7731]         131039 [128926-131528]           2400    1.00  103         1940    2029-3698       4094     0.0
1 256 1           one          10  7603 [7577-7721]         131076 [128855-131627]           2624    1.00  103         1940    2056-3094       4224     0.0
1 256 1           blud         10  7646 [7581-7788]         130122 [126387-131550]           2363    1.00  103         1952    2030-3977       4224     0.0
1 256 1           blud-again   10  7624 [7595-7721]         130752 [128853-131291]           2465    1.00  103         1944    2058-3229       4224     0.0
1 256 1           rival        10  8234 [8135-8362]         121032 [118963-122340]           2639    1.00  103         2256    2462-3953       5120     0.0
1 256 1           noring       10  7634 [7618-7758]         130544 [128770-130967]           3184    1.00  103         1960    2092-3320       4096     0.0
1 64 1            prev         10  7586 [7531-7633]         130793 [129897-132128]           839     0.99  103         482     544-934         1538     0.0
1 64 1            one          10  7553 [7522-7572]         131643 [129295-132517]           766     0.99  103         481     557-907         1404     0.0
1 64 1            blud         10  7552 [7521-7652]         131989 [129610-132456]           722     1.00  103         480     574-945         1043     0.0
1 64 1            blud-again   10  7546 [7536-7640]         131591 [129956-132413]           706     0.99  103         481     577-923         1404     0.0
1 64 1            rival        10  8313 [8247-8346]         119996 [117344-120676]           828     1.00  103         532     821-1164        1356     0.0
1 64 1            noring       10  7694 [7681-7723]         129276 [128433-129821]           906     0.99  103         489     862-963         1382     0.0
1 64 1 20000      prev         10  13761 [13699-13879]      20137 [20129-20139]              52      0.28  103         22      44-670          2176     0.0
1 64 1 20000      one          10  12623 [12511-12773]      20136 [20129-20139]              60      0.25  103         21      45-134          687      0.0
1 64 1 20000      blud         10  12612 [12186-12778]      20136 [20125-20140]              56      0.25  103         21      46-1643         830      0.0
1 64 1 20000      blud-again   10  12624 [12556-12662]      20134 [20131-20137]              54      0.25  103         21      44-279          621      0.0
1 64 1 20000      rival        10  15170 [14848-15227]      20135 [20129-20140]              94      0.31  103         23      55-256          1404     0.0
1 64 1 20000      noring       10  11862 [11649-11928]      20134 [20129-20137]              57      0.24  103         21      46-431          744      0.0
1 64 1 5000 close prev         10  41510 [41380-42119]      5028 [5027-5030]                 315     0.21  122         96      247-1209        1348     0.0
1 64 1 5000 close one          10  40254 [39951-40541]      5028 [5027-5030]                 304     0.20  122         94      239-1015        1830     0.0
1 64 1 5000 close blud         10  39499 [39194-39908]      5029 [5027-5031]                 310     0.20  122         84      250-367         1536     0.0
1 64 1 5000 close blud-again   10  39497 [39344-39640]      5029 [5027-5031]                 278     0.20  122         84      248-315         1336     0.0
1 64 1 5000 close rival        10  55500 [55340-56000]      5029 [5027-5031]                 306     0.28  122         100     254-405         1720     0.0
1 64 1 5000 close noring       10  41409 [40921-41767]      5030 [5028-5030]                 274     0.21  122         86      249-455         1594     0.0
1 64 16           prev         10  568 [565-569]            1755744 [1742877-1764214]        632     1.00  103         580     619-713         1459     0.0
1 64 16           one          10  567 [564-571]            1754144 [1742302-1773756]        636     1.00  103         579     611-755         1402     0.0
1 64 16           blud         10  567 [566-570]            1755864 [1651881-1765217]        640     1.00  103         579     624-2249        1444     0.0
1 64 16           blud-again   10  567 [565-569]            1756870 [1744239-1768074]        646     1.00  103         580     616-680         1466     0.0
1 64 16           rival        10  714 [698-727]            1398430 [1371286-1433077]        1058    1.00  103         842     1033-1071       2460     0.0
1 64 16           noring       10  592 [584-609]            1683778 [1618064-1706673]        670     1.00  103         602     649-1172        1511     0.0
```

```text
# Neoverse-N2, arm64
load              name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 1 1             prev         10  14470 [14203-15458]      35126 [32358-35455]              33      0.51  103         28      33-38           58       0.0
1 1 1             one          10  14982 [13649-16378]      34542 [32681-36002]              34      0.52  103         28      32-93           58       0.0
1 1 1             blud         10  15302 [14191-16498]      34328 [30266-35334]              34      0.52  103         28      33-116          56       0.0
1 1 1             blud-again   10  15123 [13439-15935]      34050 [32491-36136]              34      0.51  103         28      32-39           54       0.0
1 1 1             rival        10  17338 [16614-17989]      32708 [30957-33296]              36      0.56  103         30      35-39           62       0.0
1 1 1             noring       10  13738 [13004-15058]      34436 [32528-35475]              34      0.47  103         28      33-36           60       0.0
1 16 1            prev         10  5032 [4993-5098]         197470 [184615-198825]           152     0.99  103         64      140-281         210      0.0
1 16 1            one          10  5015 [4987-5112]         197826 [192848-199765]           148     0.99  103         63      142-162         206      0.0
1 16 1            blud         10  5028 [5001-5089]         197536 [176364-199060]           150     0.99  103         64      141-180         202      0.0
1 16 1            blud-again   10  5031 [5001-5076]         197782 [195101-198743]           147     0.99  103         63      137-154         208      0.0
1 16 1            rival        10  6022 [5917-6278]         165439 [155422-168125]           138     0.99  103         98      135-167         216      0.0
1 16 1            noring       10  5180 [5143-5212]         191575 [190591-193576]           153     0.99  103         67      146-159         211      0.0
1 256 1           prev         10  5273 [5197-5365]         188518 [175026-192278]           2593    1.00  103         1254    2487-4096       2778     0.0
1 256 1           one          10  5246 [5187-5282]         190064 [188163-192356]           2553    1.00  103         1242    2508-2601       2740     0.0
1 256 1           blud         10  5246 [5228-5334]         189877 [181297-190481]           2564    0.99  103         1246    2463-2678       2771     0.0
1 256 1           blud-again   10  5273 [5249-5305]         188692 [188312-189699]           2585    1.00  103         1256    2535-2623       2751     0.0
1 256 1           rival        10  5658 [5614-5698]         176076 [174783-177252]           1714    1.00  103         1529    1667-2191       3960     0.0
1 256 1           noring       10  5458 [5429-5491]         181660 [174626-183677]           2502    0.99  103         1201    2428-2834       2936     0.0
1 64 1            prev         10  5028 [4990-5067]         198016 [195234-198795]           606     0.99  103         284     594-629         928      0.0
1 64 1            one          10  5032 [4986-5154]         197760 [192476-199800]           610     0.99  103         286     585-649         808      0.0
1 64 1            blud         10  5030 [4988-5102]         196712 [189572-199053]           613     0.99  103         288     593-924         857      0.0
1 64 1            blud-again   10  5046 [5017-5125]         196224 [193936-198369]           620     0.99  103         288     601-642         895      0.0
1 64 1            rival        10  5701 [5653-5812]         174964 [167188-176615]           574     1.00  103         364     566-848         1045     0.0
1 64 1            noring       10  5226 [5196-5277]         190197 [187315-191756]           640     0.99  103         303     625-657         834      0.0
1 64 1 20000      prev         10  10805 [9950-11699]       20138 [20132-20141]              40      0.22  103         21      34-954          902      0.0
1 64 1 20000      one          10  10357 [9361-10860]       20138 [20134-20141]              60      0.21  103         21      34-1086         846      0.0
1 64 1 20000      blud         10  10386 [9855-11981]       20139 [20135-20141]              38      0.21  103         21      35-49           690      0.0
1 64 1 20000      blud-again   10  10546 [9265-11378]       20137 [20137-20139]              40      0.21  103         21      35-721          866      0.0
1 64 1 20000      rival        10  12888 [12540-13597]      20138 [20131-20141]              42      0.26  103         23      39-84           682      0.0
1 64 1 20000      noring       10  10545 [9651-10901]       20138 [20134-20141]              38      0.21  103         22      34-166          652      0.0
1 64 1 5000 close prev         10  29738 [27136-31966]      5029 [5027-5030]                 126     0.15  122         60      118-333         605      0.0
1 64 1 5000 close one          10  29840 [28328-33351]      5028 [5027-5029]                 128     0.15  122         60      115-290         416      0.0
1 64 1 5000 close blud         10  29226 [26712-29948]      5029 [5027-5037]                 131     0.15  122         54      116-617         996      0.0
1 64 1 5000 close blud-again   10  29228 [25526-31424]      5029 [5028-5030]                 128     0.15  122         53      119-616         796      0.0
1 64 1 5000 close rival        10  40081 [39228-44626]      5029 [5027-5030]                 134     0.20  122         66      122-168         672      0.0
1 64 1 5000 close noring       10  31838 [30467-33854]      5030 [5024-5030]                 116     0.16  122         58      109-141         314      0.0
1 64 16           prev         10  434 [427-437]            2294242 [2281032-2336638]        504     1.00  103         442     476-644         1281     0.0
1 64 16           one          10  432 [426-439]            2307985 [2267087-2336076]        492     1.00  103         441     477-578         1142     0.0
1 64 16           blud         10  435 [432-441]            2287512 [1856396-2305405]        517     1.00  103         444     489-2514        1102     0.0
1 64 16           blud-again   10  432 [429-435]            2309552 [2264044-2330530]        490     1.00  103         440     472-767         1164     0.0
1 64 16           rival        10  580 [576-587]            1723241 [1669107-1732231]        808     1.00  103         657     804-1237        1501     0.0
1 64 16           noring       10  436 [431-442]            2283460 [2256596-2316262]        604     1.00  103         444     536-848         992      0.0
```

**System calls of one worker per request**, `strace -f`, 1000 requests one after another after 2 s of traffic. The kept
connection waits 1 ms before each request, so that the read after a `SEND` finds nothing:

| | `prev` | `one` | `two` |
|---|---|---|---|
| Kept, ring | 2 `io_uring_enter`, 2 `recvfrom` | 1 `io_uring_enter`, 1 `recvfrom`, 1 `sendto` | the same as `one` |
| `Connection: close`, ring | 4 `io_uring_enter`, 1 `recvfrom`, 1 `close` | 3 `io_uring_enter`, 1 `recvfrom`, 1 `sendto`, 1 `close` | 1 `io_uring_enter`, 1 `recvfrom`, 1 `sendto`, 1 `close` |
| Kept, `epoll` | 1 `epoll_wait`, 1 `recvfrom`, 1 `sendto` | the same | the same |

On `epoll` a closing request counts by how far the client is ahead of the slowed server. With a script that does not
pause, `epoll_wait` was 1.00 on `prev` and 0.26 and 0.57 on `two` (two runs), `accept4` 1.29 and 1.65 against 1.23 and
1.36. With 1 ms pauses both were 2.00 on all three builds. The five other calls of such a request are the same on all.

**Instructions per request**, callgrind, `GET /` at depth 16, one connection and one batch in flight with 2 ms between
batches, three runs each. Without the pause the same build gave 865 to 917: under callgrind the read after a `SEND`
sometimes finds the next batch.

| `prev` | commit 1 | `one` | `two` |
|---|---|---|---|
| 908.4, 908.5, 908.4 | 908.6, 908.4, 909.0 | 836.1, 836.1, 836.1 | 836.1, 836.2, 839.1 |

With 8 connections and no pause (two runs each): 852.0 and 850.5, 851.5 and 852.9, 818.2 and 819.4, 818.3 and 817.9.

**Q and S, one run each,** as a sanity check only, and neither decides anything. By these medians `one` is within 4% of
both `prev` at both loads of Q, short of the 8% of its rule, and `two` is 4 to 16% below `prev` at 5000 connections a
second, around the 15% of its rule.

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
# LOAD_PATH=/ bench/run.sh 14 0.7 "1 1 1;3 64 1 20000" ...
load         name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 1 1        prev         14  19088 [17008-21328]      26834 [23590-30935]              76      0.52  103         34      62-85           112      0.0
1 1 1        one          14  18526 [16176-21496]      26822 [24951-32220]              73      0.51  103         34      59-82           94       0.0
1 1 1        two          14  18076 [16112-21578]      27794 [23253-32329]              70      0.52  103         31      58-84           100      0.0
1 1 1        prev-again   14  18399 [16933-21248]      27517 [24600-31631]              70      0.52  103         33      60-90           104      0.0
1 1 1        two-again    14  17374 [16182-20247]      28422 [24738-32304]              70      0.51  103         32      59-81           106      0.0
1 1 1        rival        14  20625 [18625-24829]      26620 [21815-30275]              76      0.56  103         34      60-104          105      0.0
1 1 1        noring       14  16928 [15996-20434]      28359 [24811-30968]              68      0.49  103         32      61-83           102      0.0
3 64 1 20000 prev         14  9442 [8282-10509]        20314 [20286-20335]              139     0.19  103         24      74-764          981      0.0
3 64 1 20000 one          14  9095 [8062-9595]         20306 [20295-20340]              145     0.18  103         24      74-1007         978      1.4
3 64 1 20000 two          14  8782 [7948-9827]         20324 [20299-20337]              128     0.18  103         24      60-4011         883      0.7
3 64 1 20000 prev-again   14  9204 [8176-10180]        20326 [20294-20350]              122     0.19  103         24      80-3862         1073     0.0
3 64 1 20000 two-again    14  8614 [7831-10367]        20318 [20291-20347]              108     0.17  103         23      74-1530         564      1.4
3 64 1 20000 rival        14  10935 [9507-12467]       20308 [20290-20333]              150     0.22  103         25      63-1036         1189     0.7
3 64 1 20000 noring       14  7889 [7440-9469]         20314 [20298-20349]              119     0.16  103         23      63-3340         908      0.0
3 64 1 20000 prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
3 64 1 20000 one          rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
3 64 1 20000 two          rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
3 64 1 20000 prev-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
3 64 1 20000 two-again    rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
3 64 1 20000 rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
3 64 1 20000 noring       rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1

# LOAD_PATH=/ bench/run.sh 14 0.7 "1 64 1 5000 close;1 64 1 10000 close" ...
load               name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 64 1 10000 close prev         14  19091 [15487-23208]      10006 [10005-10008]              366     0.19  122         54      170-20992       1439     1.4
1 64 1 10000 close one          14  18976 [15353-21193]      10006 [10005-10013]              286     0.19  122         55      178-20736       786      0.0
1 64 1 10000 close two          14  17279 [15570-19977]      10006 [10002-10388]              524     0.17  122         48      199-45824       2157     0.7
1 64 1 10000 close prev-again   14  19465 [15400-20566]      10007 [10005-10009]              301     0.20  122         54      221-1076        1182     1.4
1 64 1 10000 close two-again    14  17367 [14733-20669]      10007 [9989-10015]               420     0.17  122         47      169-2209        1390     1.4
1 64 1 10000 close rival        14  25488 [22296-34503]      10006 [10005-10017]              368     0.26  122         60      181-17664       2438     1.4
1 64 1 10000 close noring       14  17679 [14604-22103]      10006 [10005-10015]              320     0.17  122         45      181-1952        1398     1.4
1 64 1 5000 close  prev         14  23304 [16666-32035]      5030 [5009-5032]                 390     0.12  122         58      181-4096        1544     1.4
1 64 1 5000 close  one          14  21439 [14841-32201]      5030 [5029-5035]                 372     0.11  122         51      137-1917        1898     1.4
1 64 1 5000 close  two          14  20870 [15713-27562]      5030 [5028-5032]                 324     0.11  122         49      194-2475        1806     1.4
1 64 1 5000 close  prev-again   14  21648 [16733-30478]      5030 [5029-5032]                 276     0.11  122         52      202-1130        1812     0.7
1 64 1 5000 close  two-again    14  19604 [13609-26114]      5029 [5012-5031]                 237     0.10  122         44      126-1298        732      0.0
1 64 1 5000 close  rival        14  29996 [26149-33532]      5030 [5028-5032]                 322     0.15  122         59      217-920         1548     1.4
1 64 1 5000 close  noring       14  20788 [16914-24869]      5028 [5026-5030]                 246     0.11  122         46      158-871         832      1.4
1 64 1 10000 close prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
1 64 1 10000 close one          rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
1 64 1 10000 close two          rate missed by over 2% in 1 of 14 rounds, lag p99 over 200 us in 3
1 64 1 10000 close prev-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
1 64 1 10000 close two-again    rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
1 64 1 10000 close rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
1 64 1 10000 close noring       rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
1 64 1 5000 close  prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 3
1 64 1 5000 close  one          rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 3
1 64 1 5000 close  two          rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
1 64 1 5000 close  prev-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 4
1 64 1 5000 close  two-again    rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
1 64 1 5000 close  rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
1 64 1 5000 close  noring       rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
```

**Beside 1000 busy connections** (`bench/accept busy`, six interleaved rounds of `prev`, `one`, `two`): `/pass` within 38
to 68, 45 to 68 and 30 to 56 ms, a new connection within 39 to 76, 39 to 53 and 17 to 29 ms.

### Phase 12: two other machines

GitHub's runners for private repositories, 2 CPUs each, Linux 7.0.0-1020-azure, commit `d071809`, run 53213561853 of
`.github/workflows/bench.yml`. `base` is v0.2.0. Server on CPU 0, client on CPU 1, 14 rounds of 0.7 s. **These numbers and those
of the sections below are from different machines: compare only inside one table.**

- **Blud takes less CPU than `pkg/http` at every load, but not half as much.** On the AMD EPYC 7763 14% less at 16
  connections, 7 at 64, 6 at 256 and 19 at depth 16. On the Neoverse-V3 (arm64) 11, 8, 6 and 25. The gap of about half at 64
  connections belongs to the 2.3 GHz Xeon VM of the other sections. Why it is so wide there was not looked into.
- **The p99 is not Blud's strength here:** at 16 connections `pkg/http` has 88 and 254 us against 123 and 333, at 64 and 256 on
  arm64 410 and 1424 against 470 and about 1760. On x86-64 Blud's is lower at 64, and at 256 they are level.
- **Blud since v0.2.0 costs 1 to 2% more,** 4% at depth 16 on arm64: the price of phases 9 to 11 on these loads. At 256
  connections the p99 on arm64 fell from 4078 to about 1760 us for it.
- **The ring beats `epoll` by little:** 0 to 2% on x86-64 (level at 16 and 256), 2 to 6% on arm64, at depth 16 10 and 12%.
- **Two runs of one binary differ by under 1%,** against up to 25% on the Xeon VM. So these runners decide small differences from here on.
- The kernel's limit is here too: `bench/waits` gets 20 completions per wait with `min_complete` 0 and 1, and 64 with 64.
- **arm64 works:** `bench/check.sh` passes there on the ring and on `epoll` (62 s). `micro`, ns per request for the head parser and
  the reply without sockets: 119 (x86-64) and 112 (arm64) with three short headers, 209 and 222 with browser headers.

```text
# AMD EPYC 7763, x86-64
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 16 1     base         14  10507 [10348-10641]      94226 [89666-96439]              327     0.99  103         152     318-350         391      0.0
1 16 1     blud         14  10675 [10615-10712]      93132 [86898-93631]              333     0.99  103         157     330-346         372      0.0
1 16 1     blud-again   14  10678 [10597-10905]      92800 [88793-93945]              334     0.99  103         158     329-341         386      0.0
1 16 1     rival        14  12482 [12387-12552]      79727 [76086-80301]              254     0.99  103         198     243-327         344      0.0
1 16 1     noring       14  10654 [10522-10738]      93241 [87848-94184]              336     0.99  103         157     330-347         390      0.0
1 256 1    base         14  10265 [10204-10510]      97097 [89251-97761]              3691    1.00  103         2610    2867-9216       8832     0.0
1 256 1    blud         14  10398 [10353-10574]      95738 [85856-96548]              3602    0.99  103         2650    2999-9216       5888     0.0
1 256 1    blud-again   14  10372 [10210-10534]      95968 [89512-97831]              3364    1.00  103         2644    2826-7424       5632     0.0
1 256 1    rival        14  11072 [10957-11200]      89788 [88818-91172]              3791    1.00  103         3080    3304-5888       7296     0.0
1 256 1    noring       14  10308 [10191-10561]      96118 [94382-97980]              4352    0.99  103         2637    2803-5120       6400     0.0
1 64 1     base         14  10436 [10308-10549]      94650 [90621-96487]              930     0.99  103         664     741-1909        2143     0.0
1 64 1     blud         14  10536 [10452-10691]      94434 [91851-95444]              792     0.99  103         672     731-1916        2061     0.0
1 64 1     blud-again   14  10546 [10467-10955]      94075 [87019-95122]              827     0.99  103         672     744-2524        2652     0.0
1 64 1     rival        14  11356 [11265-11784]      87683 [82743-88696]              1121    0.99  103         785     1101-2783       2972     0.0
1 64 1     noring       14  10740 [10662-10878]      92884 [91501-93405]              1158    0.99  103         686     801-1180        2022     0.0
1 64 16    base         14  786 [780-793]            1266876 [1252481-1275706]        882     1.00  103         802     860-1018        3245     0.0
1 64 16    blud         14  788 [784-793]            1264318 [1256711-1269627]        898     1.00  103         803     862-1174        3296     0.0
1 64 16    blud-again   14  790 [785-800]            1262714 [1182343-1269399]        888     1.00  103         805     858-2792        3116     0.0
1 64 16    rival        14  974 [963-1028]           1024079 [934916-1034665]         1426    0.99  103         1120    1397-2917       3160     0.0
1 64 16    noring       14  876 [855-896]            1133753 [1029654-1167285]        1030    0.99  103         893     957-3119        3446     0.0
```

```text
# Neoverse-V3, arm64
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
1 16 1     base         14  4104 [4053-4162]         242729 [233598-245731]           118     1.00  103         56      110-124         134      0.0
1 16 1     blud         14  4139 [4094-4192]         240492 [232647-243606]           123     1.00  103         58      120-127         138      0.0
1 16 1     blud-again   14  4150 [4068-4387]         238667 [225130-245171]           124     1.00  103         57      117-127         148      0.0
1 16 1     rival        14  4668 [4598-4939]         212916 [201621-216176]           88      0.99  103         75      86-135          162      0.0
1 16 1     noring       14  4247 [4158-4275]         234496 [232955-239843]           123     1.00  103         59      110-125         138      0.0
1 256 1    base         14  3626 [3601-3911]         275212 [255021-277059]           4078    1.00  103         542     3228-4096       4608     0.0
1 256 1    blud         14  3658 [3632-3693]         272788 [268221-274657]           1772    1.00  103         864     1723-2033       1890     0.0
1 256 1    blud-again   14  3667 [3615-3715]         271796 [258369-275610]           1748    1.00  103         852     1667-2962       1904     0.0
1 256 1    rival        14  3913 [3888-4182]         255203 [237995-256852]           1424    1.00  103         1066    1162-4013       3404     0.0
1 256 1    noring       14  3882 [3863-4204]         256918 [237567-258405]           1918    1.00  103         966     1888-2686       2063     0.0
1 64 1     base         14  3773 [3737-4074]         264249 [244551-267107]           460     1.00  103         224     445-469         497      0.0
1 64 1     blud         14  3832 [3798-3885]         260288 [256474-262155]           470     1.00  103         230     465-477         504      0.0
1 64 1     blud-again   14  3828 [3791-4070]         260110 [237398-263147]           471     1.00  103         232     463-865         503      0.0
1 64 1     rival        14  4170 [4154-4199]         238918 [232751-240079]           410     1.00  103         266     407-434         738      0.0
1 64 1     noring       14  4016 [3979-4047]         248534 [246485-250626]           498     1.00  103         248     494-504         533      0.0
1 64 16    base         14  305 [303-307]            3270864 [3124446-3296926]        335     1.00  103         311     326-872         688      0.0
1 64 16    blud         14  316 [314-330]            3155886 [3004367-3185949]        346     1.00  103         323     338-1128        578      0.0
1 64 16    blud-again   14  316 [314-318]            3154019 [3076633-3177010]        390     1.00  103         323     339-590         596      0.0
1 64 16    rival        14  422 [420-434]            2366940 [2294856-2375441]        586     1.00  103         485     584-732         883      0.0
1 64 16    noring       14  360 [358-365]            2769166 [2736126-2788870]        411     1.00  103         367     397-421         677      0.0
```

### Phase 11b: turns that end, several accepts

`prev` is phase 11 as merged (`e803ac6`), `blud` the same with the changes of 11b and 8 accepts
in flight (measured before they were committed; 32 were merged, see the last two tables),
`rival` `pkg/http`, `noring` `blud` on `epoll`. Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44, no other load,
rounds of 0.7 s, interleaved. Built with `blood build bench_app.main --release`. Each block is one `bench/run.sh`:

```text
A     bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16;3 1000 1"   each server `APP PORT 1`
B     LOAD_ALSO="64 / 500 close" (then "256 / 2000 close", "256 / 5000 close") CLIENT_CPUS=1-2 ALSO_CPUS=3
        bench/run.sh 10 0.7 "2 256 1"
D     SERVER_CPUS=0-1 CLIENT_CPUS=2-3 bench/run.sh 14 0.7 "2 64 1 200000;2 256 1 200000"   each server `APP PORT 2`
```

**A turn on the ring ends again.** On `e803ac6`, beside 1000 busy connections the new check (`bench/accept busy`) got
no reply within 5 s in 5 of 6 runs, and 3.8 s for `/pass` in the sixth. With 11b `/pass` takes at most 58 ms and a new
connection 55 (one run of the check; bound 300 ms).

**A. CPU per request is the same up to 256 connections. At 1000 Blud looks dearer, and does more:** 12394 and 12453 ns
against 11295 and 10878. In 10 more runs of one 0.7 s window after 0.3 s of warm-up, `e803ac6` left a median 255 of the
1000 connections without any reply (111 to 371), 11b none in any run. Their requests count nowhere, so the p99 of `prev`
is that of the served ones only. (Counted with a copy of `bench/load.c` that prints the replies of each connection, not in the
repository.)

```text
# 14 rounds
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
3 1000 1   prev         14  11295 [7737-12567]       81514 [73508-118884]             9216    0.92  103         6912    6912-13312      506240   0.0
3 1000 1   blud         14  12394 [10708-16080]      73942 [57275-87417]              17536   0.90  103         12544   13824-22784     535552   1.4
3 1000 1   prev-again   14  10878 [6286-13736]       84104 [66729-149349]             9472    0.92  103         6656    6144-12288      502272   1.4
3 1000 1   blud-again   14  12453 [9557-14499]       70932 [61238-92745]              17152   0.89  103         13184   13056-21248     563968   1.4
3 16 1     prev         14  6871 [6067-8220]         145297 [121485-164552]           182     1.00  103         107     174-217         255      0.0
3 16 1     blud         14  6739 [5729-10861]        148130 [91918-174302]            185     1.00  103         104     170-529         274      0.0
3 16 1     prev-again   14  6734 [6095-7792]         148272 [128060-163890]           184     1.00  103         104     153-214         273      0.0
3 16 1     blud-again   14  6728 [5965-8039]         148414 [124227-167360]           190     1.00  103         106     158-262         250      0.0
3 256 1    prev         14  4803 [3444-6788]         207426 [144581-288990]           2201    1.00  103         1120    1244-3210       2790     0.7
3 256 1    blud         14  4656 [3418-9039]         212552 [110081-291744]           2206    1.00  103         1124    1411-5632       2692     1.4
3 256 1    prev-again   14  4491 [3798-9619]         221687 [102895-260067]           2130    0.99  103         1115    1635-3912       3100     1.4
3 256 1    blud-again   14  4308 [3249-7948]         231202 [125410-307259]           1766    1.00  103         998     981-4096        2638     1.4
3 64 1     prev         14  3840 [3287-5902]         260038 [168993-303631]           396     1.00  103         240     281-667         575      0.0
3 64 1     blud         14  3785 [3535-5478]         263824 [182296-282465]           392     1.00  103         234     280-565         540      0.0
3 64 1     prev-again   14  4373 [3643-7325]         225533 [136386-274169]           476     1.00  103         263     291-1250        630      0.0
3 64 1     blud-again   14  4297 [3612-5654]         232284 [175384-276328]           465     1.00  103         254     341-944         600      0.0
3 64 16    prev         14  338 [284-585]            2939556 [1713184-3515627]        595     1.00  103         330     412-946         1038     1.4
3 64 16    blud         14  372 [311-462]            2685856 [2162897-3207131]        608     1.00  103         366     489-1259        1036     1.4
3 64 16    prev-again   14  349 [306-432]            2852636 [2304400-3261790]        644     1.00  103         343     460-1303        1062     1.4
3 64 16    blud-again   14  376 [280-557]            2640430 [1792176-3559259]        692     1.00  103         350     394-1582        1085     2.1
```

**Depth 16 and the stop rule for the accepts.** In the table above both medians of `blud` at depth 16 are over 5% above
those of `prev` (10 and 8%), which by the rule set beforehand means 4 accepts. The same load again, 40 rounds, with
both: 8 accepts are at -1 and +3%, 4 at +7 and -1%. A third run (below, 32 accepts) has 356 against 358 ns. The first
result does not repeat and 4 is no cheaper.

```text
# 40 rounds, `blud4` has 4 accepts
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
3 64 16    prev         40  351 [272-792]            2837042 [1254781-3666193]        635     0.99  103         338     401-1252        1090     1.4
3 64 16    blud         40  348 [278-565]            2858815 [1763147-3599606]        648     1.00  103         334     381-1249        1052     1.4
3 64 16    blud4        40  374 [283-842]            2657280 [1186068-3537363]        700     1.00  103         344     396-1122        960      1.4
3 64 16    prev-again   40  334 [275-512]            2958528 [1947819-3632489]        632     1.00  103         327     405-986         972      1.4
3 64 16    blud-again   40  343 [286-649]            2910231 [1535326-3491404]        668     1.00  103         328     408-1000        984      1.4
3 64 16    blud4-again  40  330 [288-622]            3021154 [1602217-3458968]        625     1.00  103         323     381-1396        1110     1.4
```

**B. Beside 256 busy connections 2000 new ones a second are served, as many as are due; `e803ac6` serves 975.** They
wait 4.0 ms in the median and 6.4 at the p99. At 5000 a second Blud missed the rate in 4 of 10 rounds, `epoll` in none.
At 500 a second the wait is 3.7 ms in the median and 5.9 at the p99, against 5.1 and 11 before. Rows with `+` are the
second client; its latency runs from when each request was due.

```text
# also 64 / 500 close
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1    prev         10  4378 [3239-6576]         223668 [137126-302321]           1872    0.97  103         1174    1267-2907       3112     1.4
2 256 1    prev+        10  -                        514 [499-517]                    11008   0.97  122         5120    6400-51712      11776    0.7
2 256 1    blud         10  3766 [3224-4399]         257306 [219927-304664]           1735    0.98  103         928     1132-3014       2492     1.4
2 256 1    blud+        10  -                        513 [511-517]                    5888    0.97  122         3696    4096-11520      6784     1.4
2 256 1    rival        10  5964 [5390-7664]         161034 [118815-180641]           2882    0.96  103         1561    2492-3605       3920     1.4
2 256 1    rival+       10  -                        509 [464-594]                    46976   0.95  122         26240   34560-191488    49664    1.4
2 256 1    noring       10  5154 [3769-8529]         191600 [117021-264974]           2884    1.00  103         1094    1968-4608       3678     1.4
2 256 1    noring+      10  -                        514 [509-517]                    9344    1.00  122         3035    4864-13568      10496    1.4
2 256 1    prev+        rate missed by over 2% in 1 of 10 rounds, lag p99 over 200 us in 1
2 256 1    blud+        rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 1
2 256 1    rival+       rate missed by over 2% in 4 of 10 rounds, lag p99 over 200 us in 0
2 256 1    noring+      rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 1
# also 256 / 2000 close
2 256 1    prev         10  3981 [3480-5627]         245854 [166286-284154]           2144    0.96  103         1014    1443-2903       3051     1.4
2 256 1    prev+        10  -                        975 [661-1091]                   494336  0.96  122         299776  458752-661504   497280   1.4
2 256 1    blud         10  3976 [3477-8235]         240392 [101788-277484]           2014    0.96  103         1015    1691-4012       3124     2.1
2 256 1    blud+        10  -                        2031 [2027-2041]                 6400    0.96  122         4014    5120-12800      6912     2.9
2 256 1    rival        10  5562 [5346-7099]         168896 [123761-177722]           2537    0.94  103         1543    2172-5888       4992     1.4
2 256 1    rival+       10  -                        678 [558-744]                    626048  0.94  122         384768  594432-658688   630912   1.4
2 256 1    noring       10  5990 [4069-10751]        167671 [92699-245027]            3058    1.00  103         1418    1691-4608       3812     0.0
2 256 1    noring+      10  -                        2037 [2017-2054]                 9472    1.00  122         3492    4608-15104      10624    1.4
2 256 1    prev+        rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 1
2 256 1    blud+        rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 0
2 256 1    rival+       rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 0
2 256 1    noring+      rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 0
# also 256 / 5000 close
2 256 1    prev         10  3901 [3402-5566]         250714 [169687-289912]           1935    0.97  103         1011    1325-2965       2420     2.1
2 256 1    prev+        10  -                        980 [693-1148]                   735872  0.97  122         452992  700672-801280   742784   1.4
2 256 1    blud         10  4160 [3301-5570]         229100 [165712-291596]           2193    0.95  103         1048    1232-4608       2889     1.4
2 256 1    blud+        10  -                        5030 [4861-5495]                 8960    0.96  122         4174    4608-256000     10240    1.4
2 256 1    rival        10  6104 [4518-6998]         154786 [132688-212209]           2646    0.93  103         1716    2389-3011       4864     1.4
2 256 1    rival+       10  -                        600 [520-1134]                   801408  0.93  122         498560  700672-824064   807296   1.4
2 256 1    noring       10  5582 [3865-12025]        179592 [82723-256814]            3203    0.99  103         1158    1733-4096       4195     1.4
2 256 1    noring+      10  -                        5026 [4938-5061]                 13440   0.99  122         2825    4608-22016      14720    1.4
2 256 1    prev+        rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 1
2 256 1    blud+        rate missed by over 2% in 4 of 10 rounds, lag p99 over 200 us in 1
2 256 1    rival+       rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 0
2 256 1    noring+      rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 2
```

**D. At 200000 requests per second on two cores the p99 is the same for all three,** in ranges that overlap: 104 to 120
us at 256 connections, 88 to 102 at 64. The lead at 256 that phase 11 saw did not come back. Blud took 22 to 29% less CPU
than `pkg/http`.

```text
# 14 rounds
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1 200000 prev         14  5083 [4803-5821]         200030 [199842-200386]           116     1.02  103         24      78-1624         1842     0.0
2 256 1 200000 blud         14  5303 [4874-6599]         200000 [199762-200156]           120     1.06  103         25      66-522          728      0.0
2 256 1 200000 blud-again   14  5124 [4681-5784]         199962 [199863-200147]           104     1.02  103         24      72-1721         905      0.0
2 256 1 200000 rival        14  6762 [6173-7761]         199948 [199828-200094]           112     1.35  103         27      83-1377         1361     0.0
2 64 1 200000  prev         14  5134 [4601-5976]         199922 [199837-199941]           96      1.03  103         24      70-218          314      0.0
2 64 1 200000  blud         14  5001 [4564-6038]         199932 [199866-199989]           88      1.00  103         22      63-1947         304      0.0
2 64 1 200000  blud-again   14  5190 [4530-5817]         199929 [199819-204393]           102     1.04  103         24      71-13568        334      0.0
2 64 1 200000  rival        14  7032 [6412-7510]         199906 [199848-199960]           90      1.40  103         27      64-951          256      0.0
2 256 1 200000 prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1 200000 blud         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 256 1 200000 blud-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1 200000 rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 64 1 200000  prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  blud         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  blud-again   rate missed by over 2% in 1 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
```

**8 accepts are too few for many busy connections.** A turn takes at most one connection per accept in flight, and
beside 1000 busy connections there are some 50 to 80 turns a second. Of 2000 new connections a second 8 accepts serve 412,
16 serve 1254, 32 serve 2160 (with a backlog), `epoll` 2042, and `e803ac6` served 3. Beside 256 at 5000 a second the
rounds that miss the rate are 4, 1 and 0 of 10. With 32 the loads of A cost 2 to 9% more or less than with 8, 7% more at 16
connections; the review ran that load again, each binary twice, and got 6318 and 6442 ns for 8, 6218 and 6575 for 32. And the p99.9 at 1000 connections, where the client's own 1000 connects wait to be accepted, is 17 ms instead of
400. So 32 were merged (`ACCEPTS` in `src/accept.blood`).

```text
# also 256 / 5000 close, 10 rounds, `blud8` is `blud`
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1    blud8        10  4214 [3155-4775]         229478 [194801-306187]           1942    0.95  103         1086    1384-2535       2864     1.4
2 256 1    blud8+       10  -                        5025 [4799-5552]                 16256   0.96  122         4096    5888-103168     17664    1.4
2 256 1    blud16       10  4104 [3358-7318]         229778 [118891-288064]           2012    0.94  103         1102    1389-3693       3051     1.4
2 256 1    blud16+      10  -                        5026 [5011-5305]                 6912    0.94  122         4224    4864-61440      7552     0.7
2 256 1    blud32       10  4580 [4024-5972]         207590 [156608-238592]           2012    0.94  103         1155    1409-3426       3137     1.4
2 256 1    blud32+      10  -                        5024 [4984-5052]                 6400    0.94  122         4736    4864-11264      8960     1.4
2 256 1    noring       10  4603 [3504-11755]        214126 [84741-284496]            2647    0.99  103         1093    1594-4096       3422     1.4
2 256 1    noring+      10  -                        5024 [4978-5117]                 10496   0.99  122         2566    5632-27392      12032    1.4
2 256 1    blud8+       rate missed by over 2% in 4 of 10 rounds, lag p99 over 200 us in 1
2 256 1    blud16+      rate missed by over 2% in 1 of 10 rounds, lag p99 over 200 us in 0
2 256 1    blud32+      rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 0
2 256 1    noring+      rate missed by over 2% in 0 of 10 rounds, lag p99 over 200 us in 0
# also 256 / 2000 close, 10 rounds, `blud8` is `blud`
2 1000 1   blud8        10  9215 [7365-12729]        93410 [65807-113510]             32128   0.84  103         9984    27648-40448     357248   0.0
2 1000 1   blud8+       10  -                        412 [39-731]                     718464  0.84  122         620928  600320-854272   721152   0.0
2 1000 1   blud16       10  9380 [4742-11916]        85582 [71330-196351]             24064   0.84  103         11392   6400-32256      29696    1.4
2 1000 1   blud16+      10  -                        1254 [910-2413]                  415872  0.84  122         328704  179712-562944   418816   1.4
2 1000 1   blud32       10  9322 [6757-12097]        89602 [68045-131484]             14848   0.85  103         11392   10496-19200     16128    1.4
2 1000 1   blud32+      10  -                        2160 [1951-2254]                 125824  0.85  122         72576   60416-241664    129920   1.4
2 1000 1   noring       10  12708 [8881-13854]       78548 [72035-110935]             14208   1.00  103         12672   11264-18432     16640    1.4
2 1000 1   noring+      10  -                        2042 [2015-2441]                 44416   1.00  122         23296   30208-168448    46592    1.4
2 1000 1   blud8+       rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 1
2 1000 1   blud16+      rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 3
2 1000 1   blud32+      rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 4
2 1000 1   noring+      rate missed by over 2% in 2 of 10 rounds, lag p99 over 200 us in 2
# also 256 / 2000 close, another run, 10 rounds
2 1000 1   prev         10  6801 [5380-10618]        138341 [91580-183395]            9088    0.94  103         5248    5376-19200      358144   1.4
2 1000 1   prev+        10  -                        3 [1-11]                         517120  0.93  122         423168  319488-845568   517120   1.4
2 1000 1   blud8        10  9562 [7015-12435]        87316 [68673-114761]             41344   0.83  103         10496   32512-45568     361472   1.4
2 1000 1   blud8+       10  -                        344 [101-654]                    738176  0.83  122         636288  622848-826368   739456   1.4
2 1000 1   prev+        rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 0
2 1000 1   blud8+       rate missed by over 2% in 10 of 10 rounds, lag p99 over 200 us in 1
# A again with 32 accepts, 14 rounds
3 1000 1   prev         14  10447 [6227-13929]       87624 [67238-150900]             9984    0.92  103         6400    6656-19968      473600   2.1
3 1000 1   blud8        14  11620 [8599-13928]       78844 [68041-108361]             15488   0.94  103         11904   10752-17920     403200   2.9
3 1000 1   blud32       14  12487 [7786-15072]       79016 [63532-125394]             16000   0.98  103         12544   9472-20480      16896    1.4
3 16 1     prev         14  7124 [6098-8310]         140132 [120254-163359]           191     1.00  103         107     166-224         293      0.0
3 16 1     blud8        14  6744 [5841-9245]         148068 [107973-170963]           196     1.00  103         103     173-214         290      0.0
3 16 1     blud32       14  7244 [6297-8112]         137850 [122800-157888]           204     1.00  103         109     175-284         317      0.0
3 256 1    prev         14  4390 [3490-6748]         222764 [146881-283280]           2412    0.99  103         1024    1510-3779       3286     2.9
3 256 1    blud8        14  4290 [3577-9069]         231224 [109603-278432]           2067    0.99  103         1032    1588-4016       3342     2.9
3 256 1    blud32       14  4666 [3843-9512]         208770 [103070-259164]           2680    0.99  103         1071    1738-6144       3338     2.1
3 64 1     prev         14  4322 [3698-4833]         231152 [200633-269943]           434     1.00  103         270     321-789         782      1.4
3 64 1     blud8        14  4025 [3583-4929]         246214 [202481-278395]           490     1.00  103         247     323-707         724      0.0
3 64 1     blud32       14  4201 [3469-5690]         234213 [173399-288017]           476     1.00  103         250     309-965         872      0.7
3 64 16    prev         14  358 [306-433]            2771680 [2303857-3256510]        764     1.00  103         338     581-2625        1431     1.4
3 64 16    blud8        14  356 [302-623]            2724610 [1592685-3306308]        734     0.99  103         341     468-1457        1753     2.9
3 64 16    blud32       14  348 [325-457]            2851448 [2179119-3069805]        692     0.99  103         337     569-1127        1412     4.3
```

### Phase 11: many connections

`prev` is the end of 10b (`4407ff2`), `blud` the same with the extra waits of phase 11, `rival` `pkg/http`, `noring` `blud` on
`epoll`. Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44, nothing else running, 14 rounds of 0.7 s (screening 8 of
0.5 s). Rows with `+` are a second client whose requests are due at a fixed rate; its latency runs from when each was due.

**New connections beside 256 busy ones wait 4.1 ms instead of 20.9 in the median, and 12 instead of 34 at the p99** (B).
`pkg/http` takes 28 and 63 ms. Connections that are quiet most of the time get their reply after 1.4 instead of 6.7 ms (C).
The p99 of B and C is too low: the second client's window outlived the busy load by about 0.2 s (mended in 11b).

**CPU per request is the same within the noise** (A). Less at 256 connections was expected, and did not show.

```text
# screening: counting all completions of the last turn, or only its polls
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
3 256 1    prev          8  6205 [3166-18974]        158244 [52147-315462]            2795    0.99  103         1566    994-6912        4992     0.0
3 256 1    handled       8  4600 [3233-7547]         224276 [130074-308326]           1762    1.00  103         1171    1163-4608       2420     1.0
3 256 1    polls         8  5858 [3517-20584]        169444 [44536-252551]            2728    0.99  103         1474    1612-20992      4480     0.0
# A: one worker on CPU 0
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
3 16 1     prev         14  6828 [5784-7346]         146066 [135975-172681]           181     1.00  103         102     144-210         244      0.0
3 16 1     blud         14  6662 [5858-9196]         150012 [108415-170504]           176     1.00  103         106     143-368         239      0.0
3 16 1     prev-again   14  6976 [5836-7921]         143142 [126113-171137]           198     1.00  103         104     145-248         286      0.0
3 16 1     blud-again   14  6976 [6235-7837]         142882 [127357-160291]           182     1.00  103         108     149-209         256      0.0
3 256 1    prev         14  5237 [4175-9848]         190346 [101309-238628]           2316    0.99  103         1328    1461-3992       3679     1.4
3 256 1    blud         14  4466 [3151-6954]         225220 [143151-316135]           1776    1.00  103         965     999-4096        2260     1.4
3 256 1    prev-again   14  4372 [3276-6726]         228573 [147277-303583]           1959    1.00  103         995     1130-3503       4224     1.4
3 256 1    blud-again   14  5192 [3615-10586]        191126 [94380-276177]            2320    1.00  103         1220    1526-6656       3242     1.4
3 64 1     prev         14  4464 [3619-5679]         223890 [174905-275823]           604     1.00  103         266     322-877         913      1.4
3 64 1     blud         14  4818 [3570-6285]         207846 [158772-279778]           514     1.00  103         262     310-925         685      0.0
3 64 1     prev-again   14  4097 [3510-6286]         242282 [158662-284368]           442     1.00  103         250     297-657         706      0.0
3 64 1     blud-again   14  4312 [3600-5764]         231350 [173228-277304]           471     1.00  103         266     347-846         706      1.4
3 64 16    prev         14  331 [295-597]            3005752 [1636116-3385922]        685     0.99  103         319     398-2347        1407     2.9
3 64 16    blud         14  352 [297-537]            2827741 [1853092-3366080]        679     0.99  103         325     431-1143        1310     2.9
3 64 16    prev-again   14  330 [294-596]            3020474 [1678481-3386544]        530     1.00  103         328     401-978         1026     1.4
3 64 16    blud-again   14  341 [284-549]            2928288 [1817399-3516585]        604     1.00  103         332     442-1689        991      1.4
# B: beside 500 new connections per second, one request each
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1    prev         14  4706 [3340-9012]         205553 [98853-295146]            2197    0.97  103         1116    1200-3705       4864     0.7
2 256 1    prev+        14  -                        523 [517-560]                    34048   0.76  122         20864   22784-251648    39296    0.6
2 256 1    blud         14  4304 [3416-10719]        228062 [78494-287665]            2073    0.98  103         1060    1235-3616       3312     1.4
2 256 1    blud+        14  -                        518 [517-566]                    12160   0.77  122         4096    7680-392192     13824    1.1
2 256 1    rival        14  6764 [5490-7961]         137352 [115031-173381]           2642    0.94  103         2050    2174-4608       3934     0.0
2 256 1    rival+       14  -                        528 [520-607]                    62976   0.73  122         28032   29440-269568    67072    0.6
2 256 1    noring       14  5008 [3548-9151]         203190 [109042-283163]           2538    1.00  103         1186    1601-3581       3562     1.4
2 256 1    noring+      14  -                        518 [514-518]                    6656    0.78  122         2514    4096-12032      7936     1.1
2 256 1    prev+        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1    blud+        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 3
2 256 1    rival+       rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 256 1    noring+      rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
# C: beside 64 connections that share 500 requests per second
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1    prev         14  4706 [3349-6878]         211897 [144705-298124]           1858    1.00  103         1067    1151-5632       4352     0.7
2 256 1    prev+        14  -                        519 [518-523]                    10240   0.78  103         6656    7424-32256      11776    1.1
2 256 1    blud         14  4174 [3170-11763]        238956 [83775-314480]            1455    1.00  103         1022    1051-3400       1912     0.0
2 256 1    blud+        14  -                        517 [514-520]                    2406    0.78  103         1406    1730-6144       2674     0.6
2 256 1    rival        14  6856 [6023-9013]         145034 [109857-166210]           2760    1.00  103         1850    2129-5888       4864     0.0
2 256 1    rival+       14  -                        519 [519-521]                    15232   0.78  103         10752   12288-20224     15616    0.6
2 256 1    noring       14  4546 [3443-8034]         219188 [124359-289952]           2288    1.00  103         1100    1575-4352       3839     1.4
2 256 1    noring+      14  -                        517 [514-518]                    3849    0.78  103         1492    2172-6144       4736     1.1
2 256 1    prev+        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1    blud+        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 256 1    rival+       rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1    noring+      rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
```

**The p99 on two cores at an equal rate** (D). At 200000 requests per second with 256 connections Blud is lower, 136 and
212 us against 313; with 64 `pkg/http` is, 106 against 124 and 155. At 300000 `pkg/http` has the lower median, 236 against
344 and 314. At 400000 the client itself was late in 4 to 8 of 14 rounds, so that row says nothing about latency. The
ranges overlap, so by the rule of PLAN.md the matter is closed. Blud took 19 to 27% less CPU than `pkg/http` at 200000
and 300000.

```text
load           name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1 200000 prev         14  5403 [4982-6055]         199999 [199836-200142]           249     1.08  103         28      87-1504         2620     0.0
2 256 1 200000 blud         14  5412 [4725-5953]         199976 [199871-200238]           136     1.08  103         27      89-418          1585     0.0
2 256 1 200000 blud-again   14  5378 [4928-5870]         200054 [199742-200141]           212     1.08  103         28      127-1832        1558     0.0
2 256 1 200000 rival        14  7192 [6456-7773]         199976 [199699-200224]           313     1.44  103         30      68-7936         2756     0.0
2 256 1 400000 prev         14  4574 [4031-4911]         399546 [392097-421464]           1926    1.83  103         72      146-42496       3331     0.0
2 256 1 400000 blud         14  4486 [3943-4807]         399474 [398933-403695]           4352    1.79  103         76      517-32000       5376     0.0
2 256 1 400000 blud-again   14  4484 [4065-5155]         399285 [379235-401324]           1830    1.77  103         53      152-56832       3512     0.0
2 256 1 400000 rival        14  4938 [4826-4995]         399430 [398098-404390]           3048    1.98  103         314     408-22528       4150     0.0
2 64 1 200000  prev         14  5129 [4699-5950]         199920 [199847-199952]           122     1.02  103         25      78-676          703      0.0
2 64 1 200000  blud         14  5158 [4691-6270]         199932 [199795-199977]           124     1.04  103         25      79-417          384      0.0
2 64 1 200000  blud-again   14  5430 [4357-6715]         199929 [199849-200035]           155     1.08  103         26      92-574          1410     0.0
2 64 1 200000  rival        14  7048 [6761-7710]         199918 [199881-199963]           106     1.41  103         27      74-437          1101     0.0
2 256 1 200000 prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1 200000 blud         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 256 1 200000 blud-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
2 256 1 200000 rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 1
2 256 1 400000 prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 6
2 256 1 400000 blud         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 8
2 256 1 400000 blud-again   rate missed by over 2% in 1 of 14 rounds, lag p99 over 200 us in 7
2 256 1 400000 rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 4
2 64 1 200000  prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  blud         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  blud-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
2 64 1 200000  rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 0
# again at 300000
load           name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes p50 us  p99 min-max     p99.9 us steal %
2 256 1 300000 prev         14  4863 [4477-5556]         299800 [299657-300039]           382     1.46  103         38      160-8960        1606     0.0
2 256 1 300000 blud         14  4822 [4127-5060]         299820 [282806-300105]           344     1.43  103         33      127-136448      1453     0.0
2 256 1 300000 blud-again   14  4779 [4107-5441]         299840 [299517-300090]           314     1.44  103         34      142-3124        1169     0.0
2 256 1 300000 rival        14  5941 [5573-6224]         299868 [299447-301362]           236     1.78  103         39      119-15360       1086     0.0
2 256 1 300000 prev         rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 5
2 256 1 300000 blud         rate missed by over 2% in 1 of 14 rounds, lag p99 over 200 us in 2
2 256 1 300000 blud-again   rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 4
2 256 1 300000 rival        rate missed by over 2% in 0 of 14 rounds, lag p99 over 200 us in 2
== d took 69 s, load average 2.67 2.32 1.99
```

### Phase 10: what the robustness changes cost

`prev` is `71e00cf`, `blud` the merge of 10a and 10b. Two workers on CPUs 0-1, client on 2-3, 14 rounds of 0.5 s, quiet
machine. Instructions per request by callgrind (`epoll`, depth 16) fell from 867 to 827 for `/` and from 2035 to 1674 with
browser headers. **Time did not follow** (tables). A longer comparison, ratios per round to the merged tree with a 90%
bootstrap interval over 102 rounds at depth 16: `71e00cf` takes 2.6% less on `/` [0.7 to 3.6] and the same with browser
headers [-1.9 to +1.9]. So the phase costs `/` about 9 ns per pipelined request; where is not known, and the header loop
is probably not it. The old header loop with the `Host` rule, forced inline, won `bench/micro` by 5 to 30 ns per request but
tied here (+0.6% and +0.8%), and not inlined it lost 5.9% with browser headers, so the new loop stays.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# /
2 64 1     prev         14  3872 [3332-5266]         515990 [383463-605915]           259     2.00  103
2 64 1     blud         14  4066 [3543-5231]         491758 [378376-561987]           264     1.99  103
2 64 1     prev-again   14  4192 [2990-5019]         465414 [398280-660513]           266     2.00  103
2 64 1     blud-again   14  4022 [3209-4799]         489930 [408301-622902]           256     2.00  103
2 64 16    prev         14  350 [296-375]            5671694 [5284283-6625616]        280     1.98  103
2 64 16    blud         14  364 [307-419]            5431308 [4724699-6520435]        290     2.00  103
2 64 16    prev-again   14  344 [311-400]            5833004 [4953219-6369500]        316     2.00  103
2 64 16    blud-again   14  356 [304-426]            5631284 [4689064-6520813]        313     1.99  103
# / with bench/headers.txt
2 64 1     prev         14  4147 [3374-5103]         465440 [386962-586611]           244     1.98  103
2 64 1     blud         14  3836 [3244-5767]         514106 [346673-616251]           242     2.00  103
2 64 1     prev-again   14  3740 [3348-4714]         531838 [415678-597244]           254     1.99  103
2 64 1     blud-again   14  4089 [3300-4654]         474505 [399744-605834]           250     2.00  103
2 64 16    prev         14  464 [399-613]            4287638 [3260511-5007995]        348     2.00  103
2 64 16    blud         14  477 [423-562]            4145832 [3554483-4729058]        369     2.00  103
2 64 16    prev-again   14  468 [408-547]            4272861 [3651653-4850760]        366     1.98  103
2 64 16    blud-again   14  485 [441-523]            4139812 [3787458-4489584]        360     2.00  103
# /pass, 4 helpers
2 64 1     prev         14  6752 [6309-7233]         278648 [259745-304234]           497     1.88  103
2 64 1     blud         14  7012 [6470-7437]         269418 [236588-293580]           502     1.88  103
2 64 1     prev-again   14  6814 [6581-7174]         273083 [260261-285851]           522     1.88  103
2 64 1     blud-again   14  6908 [6754-8160]         269542 [225406-278692]           528     1.85  103
```

### Phase 9: fewer wake-ups for the helpers

The tree of phase 9 (`blud`) against `82afe92` (`prev`, `/tmp/blud/app_v2`, byte for byte what that tree builds to).
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, two workers on CPUs 0-1, client on 2-3, nothing else
running. `blood build bench_app.main --release -o /tmp/blud/app_p9`, then
`SERVER_CPUS=0-1 CLIENT_CPUS=2-3 LOAD_PATH=P [LOAD_ALSO=A] bench/run.sh ROUNDS SECONDS LOAD "prev=/tmp/blud/app_v2 %P 2 60 H" "blud=/tmp/blud/app_p9 %P 2 60 H" ...`,
each contender twice. Server CPU ns per request, median [min-max].

**What changed.** Helpers wait on a second channel that holds at most one call, not on the jobs. A worker calls once at
the end of a turn in which it handed something over. A helper that takes a job while more are queued calls the next, so
a handler that blocks does not hold up the jobs behind it. Before, every job woke a sleeping helper.

**Where the time went** (old tree, `/pass`, 4 and 16 helpers, 64 connections): helpers made 0.60 and 1.00 voluntary
context switches per request, which the change brings to 0.08 and 0.09. Under `strace -f -c`: 2.6 and 3.2 futex calls per
request before, 0.34 and 0.68 after; one eventfd write per request before and after. Per thread, helpers took 3.7 and
5.3 us per request. Under callgrind (`epoll`, one worker, 4 helpers) the user-space instructions were 3207 in the worker
and 2774 in the helpers, against 1886 for `/`: most of the cost was the kernel's wake, sleep and switch.

**`/pass`, 14 rounds: 22% less CPU with 4 helpers, 37% with 16.** The stop rule asked for 20%.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# 4 helpers, 0.5 s
2 64 1     prev         14  8797 [8167-10620]        226066 [188273-242381]           639     1.99  103
2 64 1     blud         14  6824 [6524-7311]         274504 [251541-291147]           512     1.88  103
2 64 1     prev-again   14  8737 [7666-11156]        226472 [177434-258172]           638     1.98  103
2 64 1     blud-again   14  6873 [6299-7166]         274302 [262077-295155]           514     1.86  103
# 16 helpers, 0.5 s
2 64 1     prev         14  10722 [9930-11674]       184128 [167844-201349]           718     1.99  103
2 64 1     blud         14  6694 [6435-7373]         278369 [240757-289405]           510     1.86  103
2 64 1     prev-again   14  10592 [8797-12798]       188716 [153076-218172]           644     1.98  103
2 64 1     blud-again   14  6726 [6477-7186]         278352 [259759-291590]           518     1.88  103
```

**After the review** (`first` is the table above's `blud`; `blud` also ends the helpers with the last `Worker.run`). The
gain holds: 22% and 37 to 39%. `/` takes 869.1, 868.0 and 867.9 instructions in `prev`, `first` and `blud` (callgrind,
`epoll`, depth 16), so its differences here are noise.

```text
# /pass, 4 helpers, 14 rounds of 0.5 s
2 64 1     prev         14  8952 [8212-10163]        220288 [194775-231300]           630     1.98  103
2 64 1     first        14  7024 [6817-7186]         267300 [253189-279088]           537     1.88  103
2 64 1     blud         14  6948 [6753-7557]         270406 [240770-278257]           526     1.87  103
2 64 1     blud-again   14  7028 [6772-7423]         263525 [245083-277038]           545     1.85  103
# /pass, 16 helpers
2 64 1     prev         14  10935 [10405-11801]      180574 [167726-192162]           708     1.99  103
2 64 1     first        14  6781 [6407-7752]         274258 [244213-293227]           504     1.88  103
2 64 1     blud         14  6899 [6605-7781]         270334 [236401-284440]           520     1.88  103
2 64 1     blud-again   14  6644 [6483-7528]         280128 [249654-289276]           497     1.87  103
# /, 4 helpers
2 64 1     prev         14  4104 [3350-5311]         482323 [346091-596818]           288     1.98  103
2 64 1     first        14  4048 [3384-5552]         486234 [349877-590743]           275     1.98  103
2 64 1     blud         14  4416 [3711-5069]         450420 [374577-533302]           308     1.98  103
2 64 1     blud-again   14  4213 [3804-5673]         461338 [348383-525631]           336     1.98  103
2 64 16    prev         14  364 [306-495]            5441363 [3960712-6473218]        352     1.98  103
2 64 16    first        14  384 [337-443]            5126960 [4318189-5877991]        354     1.98  103
2 64 16    blud         14  398 [326-460]            4950778 [4307295-6002334]        404     1.98  103
2 64 16    blud-again   14  368 [315-496]            5314054 [3751327-6313334]        386     1.98  103
```

**`/`, and `/` beside `/slow/5`.** `/` costs the same. Beside 16 `/slow/5` on 16 helpers, `/` keeps its CPU and rate. Its
p99 reads 314 and 302 against 297 and 290 us here and 311 and 302 against 325 and 326 in an earlier table, so no
difference is claimed. **The slow route itself got slower at the tail:** p99 7.4 to 7.8 ms against 6.7 to 7.0, and about
1% fewer replies.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# /, 4 helpers, 14 rounds of 0.5 s
2 64 1     prev         14  3800 [3176-4133]         523632 [481953-629450]           250     1.98  103
2 64 1     blud         14  3651 [3216-4443]         542270 [445556-615519]           255     1.98  103
2 64 1     prev-again   14  3566 [3141-4488]         544054 [445512-636552]           248     1.98  103
2 64 1     blud-again   14  3608 [3307-5264]         548647 [376053-610700]           245     1.98  103
2 64 16    prev         14  328 [277-362]            6002048 [4528043-7145530]        319     1.98  103
2 64 16    blud         14  324 [272-395]            6114190 [5060762-7343321]        298     2.00  103
2 64 16    prev-again   14  334 [281-364]            5855996 [5445141-6963272]        278     1.98  103
2 64 16    blud-again   14  299 [255-346]            6493046 [5757619-7847492]        296     1.98  103
# / beside 16 /slow/5, 16 helpers, 14 rounds of 0.6 s
2 64 1     prev         14  4282 [3420-5185]         464142 [378928-579875]           297     1.98  103
2 64 1     prev+        14  -                        2940 [2848-2959]                 7040    1.51  103
2 64 1     blud         14  4274 [3504-6763]         454138 [293152-565839]           314     1.98  103
2 64 1     blud+        14  -                        2892 [2788-2932]                 7808    1.51  103
2 64 1     prev-again   14  4430 [3421-5982]         444814 [325838-579615]           290     1.98  103
2 64 1     prev-again+  14  -                        2922 [2847-2954]                 6656    1.50  103
2 64 1     blud-again   14  4240 [3695-5233]         463769 [375724-532177]           302     1.97  103
2 64 1     blud-again+  14  -                        2908 [2799-2936]                 7424    1.51  103
```

**A fast job behind slow ones.** `/pass` beside `/slow/50`, with more helpers than slow requests, is no worse, and the
slow route keeps its 320 and 60 replies per second. The p99 of `/pass` swings between runs of either tree (with 17
helpers, 500 to 1700 us in an earlier table), so only the slow route's 51 ms and the absence of a jump count.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# 64 helpers, beside 16 /slow/50
2 64 1     prev         14  10186 [9787-11088]       192187 [175824-202602]           660     1.98  103
2 64 1     prev+        14  -                        320 [320-320]                    51072   1.37  103
2 64 1     blud         14  6934 [6591-7881]         266412 [234657-290743]           580     1.86  103
2 64 1     blud+        14  -                        320 [320-320]                    50944   1.29  103
2 64 1     prev-again   14  10595 [9523-12611]       186365 [155912-208211]           736     1.98  103
2 64 1     prev-again+  14  -                        320 [320-320]                    50944   1.36  103
2 64 1     blud-again   14  6862 [6425-7258]         271072 [257087-298203]           511     1.87  103
2 64 1     blud-again+  14  -                        320 [320-320]                    50944   1.29  103
# 17 helpers, beside 16 /slow/50
2 64 1     prev         14  6862 [6438-7170]         266858 [232643-286424]           524     1.83  103
2 64 1     prev+        14  -                        320 [320-320]                    50944   1.28  103
2 64 1     blud         14  6688 [6306-7087]         283306 [223273-299688]           518     1.87  103
2 64 1     blud+        14  -                        320 [320-320]                    51200   1.28  103
2 64 1     prev-again   14  6979 [6596-7231]         261108 [220070-282893]           680     1.83  103
2 64 1     prev-again+  14  -                        320 [320-320]                    51712   1.25  103
2 64 1     blud-again   14  6576 [6167-7104]         280214 [236872-305290]           490     1.85  103
2 64 1     blud-again+  14  -                        320 [320-320]                    51584   1.30  103
# 4 helpers, beside 3 /slow/50
2 64 1     prev         14  6616 [6381-7014]         274769 [245098-284481]           586     1.81  103
2 64 1     prev+        14  -                        60 [60-60]                       51200   1.25  103
2 64 1     blud         14  6652 [6190-7326]         279467 [231984-296219]           536     1.87  103
2 64 1     blud+        14  -                        60 [60-60]                       51840   1.27  103
2 64 1     prev-again   14  6842 [6418-7250]         255918 [221931-294099]           824     1.79  103
2 64 1     prev-again+  14  -                        60 [60-60]                       51968   1.23  103
2 64 1     blud-again   14  6669 [6236-6821]         266938 [238074-312627]           738     1.79  103
2 64 1     blud-again+  14  -                        60 [60-60]                       51840   1.21  103
```

**Where it gains nothing, or costs.** At 4 connections the cores are idle and there is little to batch: the same CPU,
and 3 to 8% fewer requests/s in medians whose ranges overlap.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# /pass, 4 helpers, 4 connections, 14 rounds of 0.6 s
2 4 1      prev         14  27236 [24590-31473]      55229 [50140-57839]              168     1.48  103
2 4 1      blud         14  26489 [21966-29434]      53376 [46359-57935]              160     1.43  103
2 4 1      prev-again   14  26958 [23552-29984]      56098 [45815-60140]              165     1.49  103
2 4 1      blud-again   14  27045 [22754-30897]      51470 [40995-57688]              164     1.43  103
```

A handler that waits needs a wake-up of its own, as before. At `/slow/1` the rate is unchanged (bound by the sleep); CPU
is about 10% higher with 16 helpers, with ranges that overlap, and 6% lower with 64. With 16 `/slow/5` and nothing else a
helper takes 22 to 23 us per request against 16 (`schedstat`, 3 alternating runs of 4 s): 6 to 7 us more for a request
that waits on an idle server. A handler that only makes a short call, `/slow/0`, gets the whole gain.

```text
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
# 16 helpers, /slow/0, 8 rounds of 0.6 s
2 64 1     prev          8  11130 [9075-12087]       178169 [165373-214813]           717     1.98  103
2 64 1     blud          8  7049 [6550-7127]         270301 [265578-284888]           504     1.90  103
2 64 1     prev-again    8  11145 [10687-13741]      177157 [144296-185508]           776     1.98  103
2 64 1     blud-again    8  6919 [6806-7389]         271610 [257054-281496]           497     1.89  103
# 16 helpers, /slow/1
2 64 1     prev          8  25630 [23663-31619]      14070 [13700-14126]              5632    0.36  103
2 64 1     blud          8  26920 [19923-34666]      13953 [13456-14217]              5632    0.38  103
2 64 1     prev-again    8  23760 [22480-33385]      14028 [13938-14103]              5504    0.33  103
2 64 1     blud-again    8  27466 [22517-29872]      13997 [13644-14197]              5888    0.38  103
# 64 helpers, /slow/1
2 64 1     prev          8  26496 [24719-30665]      49862 [46730-51233]              1830    1.33  103
2 64 1     blud          8  25546 [24484-26768]      50352 [47928-51722]              1757    1.28  103
2 64 1     prev-again    8  27080 [26355-28970]      49775 [47740-50036]              1818    1.35  103
2 64 1     blud-again    8  24906 [24478-25978]      50622 [49381-51033]              1722    1.26  103
# epoll (under bench/noring), /pass, 4 helpers, 8 rounds of 0.5 s
2 64 1     prev          8  15124 [14584-15692]      132476 [127410-135623]           952     2.00  103
2 64 1     blud          8  9498 [9008-10556]        206322 [182996-215301]           605     1.94  103
2 64 1     prev-again    8  14918 [13670-15496]      134029 [127723-147725]           904     2.00  103
2 64 1     blud-again    8  9874 [9270-11156]        196289 [173844-209663]           664     1.94  103
```

**Bursts of blocking jobs have a longer tail,** because helpers wake one after another (found in review). 32 `/slow/5` at
once on 32 helpers, two workers saturated with `/` at depth 16, 3 alternating runs of 4 s: bursts later than 10 ms went
from 7 to 9 of about 630 to 24 to 31 of about 594, the p90 from 6.3-6.5 to 7.2-7.6 ms, the worst from 11.5 to 24.1 ms.

**Tried and dropped** (screening, 8 rounds of 0.5 s, `/pass`, one table per helper count):

| Change | 4 helpers, CPU ns | 16 helpers | Why not |
|---|---|---|---|
| Old tree | 9532 / 9116 | 10997 / 11489 | |
| Helpers look again before they sleep (`std.os.cpu_count` turns std's spin on) | 9285 / 9452 | 11912 / 12205 | No gain, and `serve` would need the FFI capability |
| Jobs sent at the end of the turn, one by one | 9056 / 9260 | 10986 / 11369 | No gain: still a wake-up each |
| A helper drains the queue, then signals each worker once | 9016 / 8954 | 10716 / 10926 | No gain |
| A turn's jobs as one channel item | 6778 / 6572 | 6374 / 6651 | A fast job waits behind a slow one: `/slow/50` p99 100 to 201 ms, not 51 to 53 |
| The same, and one signal per batch | 6126 / 5963 | 5815 / 6000 | The same, and replies wait for the batch |
| One call at a time, made at the hand-over, not at the end of the turn | 7563 / 7562 | 7242 / 7132 | Deferred is 5 to 6% cheaper (next paragraph) |
| Room for two calls | | 7238 / 6998 against 6540 / 6636 | `/slow/5` p99 a little lower, `/pass` 7% dearer |

The hand-over row is from a version with a flag beside the channel that counted the call under way; calling at the end
of the turn it gave 7086 / 7168 and 6888 / 6776. The flag gave nothing over the channel alone (6659 / 6726 against
6588 / 6524 with 16 helpers), so there is none.

**One trap.** With the body of `Helper.run`'s loop in a function of its own, `GET /` at depth 16 took 30 to 41 more
instructions per request (899 against 867 on `epoll`, 931 against 890 on the ring; 4% in time, seen in three runs).
Inline, as it is, the count is 866.5 to 867.0.

### Phase 8: the epoll fallback

The tree of phase 8 (`blud`) against `145f634` (`prev`, `/tmp/blud/app_p7`, byte for byte what `145f634` builds to).
Server CPU ns per request, median [min-max] of 14 rounds of 0.7 s, one worker on CPU 0, client on 1-3, nothing else
running. `blood build bench_app.main --release -o /tmp/blud/app_p8`, `bench/rival/stage.sh /tmp/blood /tmp/blud/rival_p8`,
`cc -O2 -o /tmp/blud/noring bench/noring.c`, `python3 -I bench/accept/www.py /tmp/blud/www bench`.

**On the ring: no loss in time that shows, and a few instructions more per request.**

```text
$ LOAD_PATH=/ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "prev=/tmp/blud/app_p7 %P 1" \
      "blud=/tmp/blud/app_p8 %P 1" "prev-again=/tmp/blud/app_p7 %P 1" "blud-again=/tmp/blud/app_p8 %P 1"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     prev         14  6720 [5486-7737]         148828 [129223-179641]           176     1.00  103
3 16 1     blud         14  5956 [5554-7211]         167880 [138649-180016]           162     1.00  103
3 16 1     prev-again   14  6664 [5461-8711]         150032 [114773-183090]           180     1.00  103
3 16 1     blud-again   14  5926 [5435-7227]         166601 [138342-183929]           162     1.00  103
3 256 1    prev         14  5142 [3180-13139]        207452 [75007-318847]            2208    0.99  103
3 256 1    blud         14  4124 [2953-7594]         242454 [129772-338578]           1906    0.99  103
3 256 1    prev-again   14  4526 [3200-12131]        216322 [82412-312379]            2069    1.00  103
3 256 1    blud-again   14  4943 [3312-10172]        202272 [95480-297530]            2057    0.99  103
3 64 1     prev         14  4250 [3267-5733]         235405 [174384-301712]           498     1.00  103
3 64 1     blud         14  3744 [3461-4477]         267137 [223329-288884]           400     1.00  103
3 64 1     prev-again   14  3815 [3508-6523]         262058 [153286-285051]           386     1.00  103
3 64 1     blud-again   14  3976 [3537-8863]         251614 [112803-282678]           396     1.00  103
3 64 16    prev         14  303 [271-513]            3279590 [1893991-3653610]        597     1.00  103
3 64 16    blud         14  290 [270-595]            3406800 [1681044-3704940]        502     1.00  103
3 64 16    prev-again   14  323 [265-428]            3076506 [2336156-3776701]        612     1.00  103
3 64 16    blud-again   14  320 [276-393]            3125938 [2542329-3623976]        546     1.00  103
```

No claim either way at 16 connections: here `blud` is lower than `prev`, in a run of the same table before the last
change it was not (5958 and 6240 against 5960 and 5744).

**Stop rule, instructions.** `valgrind --tool=callgrind` runs the server on its ring, `callgrind_control -z` and `-d`
enclose 400 rounds of 16 pipelined `GET /` on each of 8 connections. User-space instructions per request, three
interleaved runs:

| | run 1 | run 2 | run 3 | median |
|---|---|---|---|---|
| `prev` | 997.8 | 1005.0 | 994.2 | 997.8 |
| `blud` | 1009.0 | 1014.2 | 1007.3 | **1009.0** |
| `blud` before `@inline(never)` on `read_some` | 1012.4 | 1014.4 | 1010.6 | 1012.4, over the limit |

The limit is a median of 1010, so it **passes by 1.0**, which is less than the runs differ by, and one run of three is
over it. The count moves with how many requests a turn holds. With one connection and one batch of 16 in flight it
repeats to 0.05: `prev` 1065.55, `blud` 1069.76 (+4.2), and 1071.82 (+6.3) before the change. What is left is mostly
the ring held in a `Vec`: at each use a length test for the backend and another for the index. The time half of the rule
(both medians of `blud` more than 5% above both of `prev` at `3 64 1` or `3 64 16`) is not met: no median of `blud` is
above both.

`bench/micro`, `answer_all` alone with `bench/headers.txt`, median of 14 interleaved runs of the minimum, before and
after: 98.7 and 98.7 ns for `GET /`, 117.8 and 117.8 ns for the parameter route.

**The fallback.** `epoll` is `blud` under `noring`, `rival-noring` is `pkg/http` under it, which then runs on `epoll`.
Checked once in `/proc/PID/fd`: under `noring` both hold an `eventpoll` and no `io_uring`, without it an `io_uring`.

```text
$ LOAD_PATH=/ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "epoll=/tmp/blud/noring /tmp/blud/app_p8 %P 1" \
      "blud=/tmp/blud/app_p8 %P 1" "rival=/tmp/blud/rival_p8 %P" "rival-noring=/tmp/blud/noring /tmp/blud/rival_p8 %P" \
      "epoll-again=/tmp/blud/noring /tmp/blud/app_p8 %P 1"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     epoll        14  7362 [6926-10774]        135080 [92802-143651]            255     1.00  103
3 16 1     blud         14  6036 [5226-6955]         165656 [143766-188564]           168     1.00  103
3 16 1     rival        14  8698 [7695-11397]        114950 [87719-129940]            212     1.00  103
3 16 1     rival-noring 14  7734 [6949-9357]         129320 [105322-143858]           280     1.00  103
3 16 1     epoll-again  14  7244 [6613-8991]         138042 [111200-152956]           265     1.00  103
3 256 1    epoll        14  4318 [3602-12364]        233260 [80864-281534]            1969    1.00  103
3 256 1    blud         14  3782 [3197-5671]         264389 [173788-308254]           1666    1.00  103
3 256 1    rival        14  6664 [6135-9144]         148948 [110513-162975]           2702    1.00  103
3 256 1    rival-noring 14  5864 [4229-11771]        170728 [83723-238984]            2251    1.00  103
3 256 1    epoll-again  14  4813 [3160-11167]        207736 [89536-316392]            1832    1.00  103
3 64 1     epoll        14  5043 [4623-6803]         197027 [146971-216260]           600     1.00  103
3 64 1     blud         14  3808 [3425-5112]         262554 [195568-291877]           326     1.00  103
3 64 1     rival        14  8199 [7669-9458]         121536 [105703-129213]           880     1.00  103
3 64 1     rival-noring 14  5800 [4623-7870]         171224 [127039-216275]           667     1.00  103
3 64 1     epoll-again  14  4927 [4406-9705]         203035 [101543-226917]           616     1.00  103
3 64 16    epoll        14  432 [368-586]            2312116 [1705121-2721893]        782     1.00  103
3 64 16    blud         14  304 [269-442]            3281002 [2230088-3775068]        516     1.00  103
3 64 16    rival        14  540 [494-716]            1851058 [1396894-2022643]        955     1.00  103
3 64 16    rival-noring 14  736 [605-882]            1359164 [1133267-1653735]        1311    1.00  103
3 64 16    epoll-again  14  460 [392-804]            2170611 [1226383-2551989]        810     1.00  103
```

On `epoll` Blud takes less CPU than `pkg/http` on either of its backends at all four loads; against `pkg/http` on
`epoll` by 5% at 16 connections, 13% at 64, 18% at 256 (ranges overlap widely) and 37% at depth 16, by the higher of
its two medians. Against its own ring it takes 20 to 22% more at 16 connections, 29 to 32% more at 64, 14 to 27% at 256
and 42 to 51% more at depth 16.

A request that goes to a helper (`app %P 1 60 4`), a 100 KB reply from memory and a file of 100 KB
(`app %P 1 60 0 /tmp/blud/www`, `rival %P 1 /tmp/blud/www`), at `3 64 1`:

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /pass
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     epoll        14  8068 [7830-9910]         123954 [102337-126850]           803     1.00  103
3 64 1     blud         14  6432 [5978-9817]         155467 [100377-167249]           715     1.00  103
3 64 1     epoll-again  14  8298 [7789-9842]         119499 [101584-126526]           864     1.00  103
3 64 1     blud-again   14  6498 [6209-7981]         153849 [125277-161034]           752     1.00  103
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /copy/100
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     epoll        14  21634 [17365-23829]      46212 [41349-56854]              2242    1.00  102506
3 64 1     blud         14  24070 [22243-40459]      40330 [23298-43661]              2048    0.96  102506
3 64 1     epoll-again  14  21562 [18107-40313]      46110 [24797-54411]              2370    1.00  102506
3 64 1     blud-again   14  23478 [20637-28748]      40719 [32789-48446]              2009    0.96  102506
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /file/f100.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     epoll        14  12660 [10414-23946]      78970 [41158-97057]              1586    1.00  102557
3 64 1     blud         14  12663 [11936-17800]      78462 [56166-83629]              1066    1.00  102557
3 64 1     rival        14  29766 [28510-48867]      33050 [19291-34067]              2864    0.97  102656
3 64 1     rival-noring 14  29668 [28039-41114]      33437 [24315-35654]              2486    1.00  102656
3 64 1     epoll-again  14  12854 [10003-18422]      78278 [54272-99943]              1494    1.00  102557
```

A request that waits for a helper costs 25 to 28% more on `epoll`. The 100 KB reply from memory takes 8 to 10% less there, where it is
sent at once instead of through the ring. The file costs the same, and less than half of what `pkg/http` takes.

### Phase 7: after the review

The committed phase 7 (`before`, 8eddb79) against the same with the fixes: about 1 MiB of files per turn of a
connection, and the longer idle timeout while a file is sent.

**Latency beside pipelined files.** One worker on CPU 0; 8 client processes on CPUs 1-2, each with 32 requests for one
file in flight on one connection; another connection on CPU 3 asks for `/` every 2 ms for 6 s. Three runs each:

| File | `/` p50, before | `/` p50, after | max, before | max, after |
|---|---|---|---|---|
| 1 MiB | 31 to 48 ms | 2.6 to 3.4 ms | 113 to 123 ms | 6 to 8 ms |
| 900 KB | 17 to 37 ms | 9.3 to 9.6 ms | 100 to 142 ms | 14 to 17 ms |
| 100 KB | 5.7 to 6.0 ms | 3.6 to 3.7 ms | 11 to 14 ms | 7 to 22 ms |

**A file asked for alone costs the same.** Server CPU per request: 100 KB, 64 connections, median of 14 rounds, 14078
ns before and 14092 after; pipelined 16 times 24742 and 25006. 1 MiB, one connection, 14 runs of 1000 requests: medians
385 and 338 us with ranges of 99 to 553, so no difference shows.

**Requests without a file.** `prev` is ddda3f5, before phase 7:

```text
$ LOAD_PATH=/ bench/run.sh 14 0.7 "3 64 1;3 64 16" "blud=/tmp/blud/app_p7r %P 1" "blud-again=/tmp/blud/app_p7r %P 1" \
      "prev=/tmp/blud/app_p6 %P 1"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         14  3719 [3331-6311]         268832 [160681-300140]           343     1.00  103
3 64 1     blud-again   14  3786 [3217-5349]         262178 [186881-306363]           395     1.00  103
3 64 1     prev         14  4010 [3531-8467]         251132 [118085-287195]           466     1.00  103
3 64 16    blud         14  286 [266-442]            3491170 [2260393-3755320]        458     1.00  103
3 64 16    blud-again   14  290 [267-626]            3424526 [1618966-3744547]        504     1.00  103
3 64 16    prev         14  284 [264-414]            3521748 [2417677-3791928]        489     1.00  103
```

### Phase 7: files

The tree of phase 7 on ddda3f5; `prev` is ddda3f5 itself. Server CPU ns per request, median [min-max] of 14 rounds of
0.7 s, one worker on CPU 0, client on 1-3. `blood build bench_app.main --release -o /tmp/blud/app_p7`,
`bench/rival/stage.sh /tmp/blood /tmp/blud/rival_p7`, `python3 -I bench/accept/www.py /tmp/blud/www bench`.

**Requests without a file cost the same.** `bench/micro`, `answer_all` alone, minimum of 400 samples, median of 14
interleaved runs, before and after: 31.7 and 31.7 ns for `GET /`, 118.3 and 117.8 ns for the parameter route with
browser headers. Through the server:

```text
$ LOAD_PATH=/ bench/run.sh 14 0.7 "3 64 1;3 64 16" "blud=/tmp/blud/app_p7 %P 1" "blud-again=/tmp/blud/app_p7 %P 1" \
      "prev=/tmp/blud/app_p6 %P 1"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         14  3892 [3650-4953]         256028 [198959-277178]           431     1.00  103
3 64 1     blud-again   14  3953 [3425-8451]         253122 [119989-291959]           401     1.00  103
3 64 1     prev         14  3980 [3606-5702]         253106 [175334-274558]           402     1.00  103
3 64 16    blud         14  300 [263-376]            3313288 [2656244-3800141]        509     1.00  103
3 64 16    blud-again   14  302 [281-415]            3287286 [2444252-3562782]        547     1.00  103
3 64 16    prev         14  301 [270-497]            3317848 [2011455-3701799]        542     1.00  103
```

**Files.** `copy` is `res.text` of that many KB from one buffer in memory, measured twice. `file` is `res.file`: up to
36 KiB from memory, above that `send` of the head and `sendfile`. `rival` is `http.serve_file` of `pkg/http`, which opens
and reads the file for each request and sends about 100 bytes more of head.

| Size | Copy | File | `pkg/http` | File against the faster copy |
|---|---|---|---|---|
| 16 KB | 6844 / 6561 | 7152 | 13426 | +9%, both from memory, ranges overlap |
| 40 KB | 11750 / 10758 | 10566 | 17682 | -2%, within the noise |
| 56 KB | 14064 / 14600 | 10630 | 20222 | -24% |
| 100 KB | 23280 / 23552 | 12779 | 30848 | **-45%** |
| 240 KB | 55728 / 52456 | 18409 | 62160 | -65% |

The stop rule asked for 20% at 100 KB, so large files are sent with `sendfile`.

```text
$ A="/tmp/blud/app_p7 %P 1 60 0 /tmp/blud/www"
$ for kb in 16 40 56 100 240; do bench/run.sh 14 0.7 "3 64 1" "copy@/copy/$kb=$A" "copy-again@/copy/$kb=$A" \
      "file@/file/f$kb.txt=$A" "rival@/file/f$kb.txt=/tmp/blud/rival_p7 %P 1 /tmp/blud/www"; done
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /, paths copy=/copy/16 copy-again=/copy/16 file=/file/f16.txt rival=/file/f16.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     copy         14  6844 [6196-10607]        145013 [92914-159045]            740     0.99  16489
3 64 1     copy-again   14  6561 [6096-9304]         152433 [107456-161654]           706     0.99  16489
3 64 1     file         14  7152 [6239-10339]        140904 [96696-160252]            738     1.00  16539
3 64 1     rival        14  13426 [12326-21206]      74848 [47146-81114]              1396    1.00  16638
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /, paths copy=/copy/40 copy-again=/copy/40 file=/file/f40.txt rival=/file/f40.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     copy         14  11750 [10477-17829]      84504 [56069-95415]              1168    1.00  41065
3 64 1     copy-again   14  10758 [10329-13460]      92925 [74273-96774]              988     1.00  41065
3 64 1     file         14  10566 [9736-11913]       94908 [82726-101616]             920     1.00  41115
3 64 1     rival        14  17682 [17165-28131]      56542 [35034-58501]              1598    1.00  41214
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /, paths copy=/copy/56 copy-again=/copy/56 file=/file/f56.txt rival=/file/f56.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     copy         14  14064 [12122-28667]      71090 [34874-81299]              1205    1.00  57449
3 64 1     copy-again   14  14600 [12766-18740]      68478 [52589-79424]              1215    1.00  57449
3 64 1     file         14  10630 [9871-12389]       94049 [80702-99833]              893     1.00  57499
3 64 1     rival        14  20222 [19294-30911]      49516 [32345-51820]              1825    1.00  57598
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /, paths copy=/copy/100 copy-again=/copy/100 file=/file/f100.txt rival=/file/f100.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     copy         14  23280 [21363-34892]      41414 [26607-45555]              1907    0.97  102506
3 64 1     copy-again   14  23552 [20242-32353]      40724 [29137-47978]              1960    0.96  102506
3 64 1     file         14  12779 [11578-20550]      77673 [48653-85120]              1080    1.00  102557
3 64 1     rival        14  30848 [29111-43254]      31608 [22454-32872]              3146    0.97  102656
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /, paths copy=/copy/240 copy-again=/copy/240 file=/file/f240.txt rival=/file/f240.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     copy         14  55728 [48205-67931]      17087 [14085-19851]              4608    0.94  245866
3 64 1     copy-again   14  52456 [50068-57215]      18225 [16973-18907]              4352    0.96  245866
3 64 1     file         14  18409 [17638-28085]      53938 [35090-55871]              1558    1.00  245917
3 64 1     rival        14  62160 [59821-73636]      15262 [12800-15981]              5888    0.94  246016
```

**Where `sendfile` begins to pay** (`SMALL_FILE`). The plan had 48 KiB. The copy of a build with that limit against
`sendfile` of one with 16 KiB, same command, one run per size and two at 40 KB:

| Size | Copy | `sendfile` |
|---|---|---|
| 24 KB | 9430 / 7860 | 10200 |
| 32 KB | 9254 / 9430 | 10164 |
| 36 KB | 10478 / 11116 | 10766 |
| 40 KB | 11739 / 10832, 11900 / 11252 | 10229, 10682 |
| 48 KB | 12770 / 12522 | 10398 |

So the limit is 36 KiB. Not measured: pipelined file requests, where a large file ends the batch and the copy does not,
files that are not in the page cache, and `/file-later`.

### Phase 6, user-space path: requests as a browser sends them

`GET /users/42/posts/7` with the 13 header lines of `bench/headers.txt` (542 bytes), on the 40-route table. "v1" is the
binary before this work, commit bc76e90. Micro is `answer_all` on 16 requests in memory, minimum ns per request, which
repeats to about 0.1 ns: `bench/micro/build.sh /tmp/blud/micro/x && taskset -c 0 /tmp/blud/micro/x bench/headers.txt
/users/42/posts/7`. Depth 16 is median server CPU ns per request, 14 rounds of 0.7 s, each contender twice.

| Candidate | Micro | Depth 16 in `run.sh` | Decision |
|---|---|---|---|
| A. Framing names by 8-byte loads, not three `eq_ignore_ascii_case` (found by the profile) | 132.3 -> 117.9 | 439 / 426 against v1 452 / 498; reversed order 442 / 438 against 455 / 452 | **kept** |
| B. One 32-byte window for several header lines | 117.9 -> 122.5 | not run | dropped, slower |
| B. The same with a 64-byte mask, which needs 64 zero bytes of padding instead of 32 | 117.9 -> 110.4 | 422 / 434 against A 422 / 446 | dropped, within the noise |
| B. One 16-bit compare for CRLF in place of four checks | 117.9 -> 128.2 | not run | dropped, slower |
| C. `@inline(always)` on `child` and `end_length_line`, both called in the assembly despite `@inline` | 117.9 -> 116.4 | not run: 0.3% of the server's CPU per request, below what it resolves | dropped |
| One reserved region per reply; a static-path table; `--pgo` | | | not tried: B and C gave nothing, which is the stop rule |

At depth 16 A was 3 to 9% less CPU per request in three runs; the micro benchmark's 14 ns would be about 3%. The gap is
near the noise of one run, but all six medians with A are below all five of v1 in those runs. At depth 1 no difference
shows.

Where the time went before A (callgrind on the micro benchmark, 2440 instructions per request): head parser 61%, of
which the header line loop about 800 instructions and the `Connection: keep-alive` line about 430 in
`eq_ignore_ascii_case`; route walk 25%; reply 7%. `answer_all` takes 50 ns with the three headers `load.c` sends by
default, 109 ns with the browser set without its `Connection` line and 132 ns with it. This machine has no `perf`, so
the server itself was not profiled; `answer_all` is about a quarter of its CPU per request at depth 16.

The starting point, and the result, against `pkg/http`:

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /users/42/posts/7, headers bench/headers.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         14  4324 [3700-5550]         230968 [180138-270200]           461     1.00  102
3 64 1     blud-again   14  4150 [3832-6630]         241276 [152955-260913]           462     1.00  102
3 64 1     rival        14  7831 [7374-9317]         126127 [107306-135582]           838     1.00  102
3 64 16    blud         14  486 [425-680]            2053960 [1469690-2351774]        884     0.99  102
3 64 16    blud-again   14  504 [452-658]            1969328 [1519129-2212830]        991     1.00  102
3 64 16    rival        14  1732 [1434-2211]         568518 [439303-687357]           2514    0.99  102
```

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /users/42/posts/7, headers bench/headers.txt
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         14  4086 [3419-8644]         244716 [115655-292464]           448     1.00  102
3 64 1     blud-again   14  3800 [3445-5745]         261280 [174020-289624]           352     0.99  102
3 64 1     v1           14  3998 [3393-6906]         250105 [142710-290438]           404     1.00  102
3 64 1     rival        14  7534 [7109-10979]        131762 [92368-140623]            820     1.00  102
3 64 16    blud         14  428 [417-594]            2337070 [1682639-2396684]        694     1.00  102
3 64 16    blud-again   14  422 [411-590]            2342368 [1693842-2437172]        703     1.00  102
3 64 16    v1           14  452 [428-560]            2213340 [1786153-2328037]        772     1.00  102
3 64 16    rival        14  1870 [1671-2340]         519564 [421232-589905]           2622    0.99  102
```

### Phase 6, socket patterns in the C probe

`bench/probe.c reread+A+B`, on top of `reread`, which is Blud's pattern. Median CPU ns per request, 14 rounds of 0.7 s,
Intel Xeon 2.30 GHz, 4 CPUs, Linux 6.18.44, server on CPU 0, client on 1-3. Two runs, each with `reread` twice:
`bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "reread=/tmp/blud/probe6 reread %P" "fixed=/tmp/blud/probe6 reread+fixed %P"` and so on.

| Pattern | 16 | 64 | 256 | 64, 16 pipelined |
|---|---|---|---|---|
| `reread`, twice | 6782 / 6383 | 3956 / 3714 | 5250 / 4378 | 280 / 273 |
| `fixed`: registered descriptors | 6374 | 3923 | 5138 | 282 |
| `maccept`: multishot accept | 6862 | 3718 | 4129 | 280 |
| `regring`: registered ring | 6443 | 4400 | 4792 | 289 |
| `reread`, twice, second run | 6586 / 6304 | 3736 / 3612 | 3638 / 4166 | 286 / 318 |
| `park`: one waiting ring `RECV`, no poll | 5968 | 4080 | 4050 | 316 |
| `park+fixed+regring` | 6146 | 3868 | 4796 | 291 |
| `fixed+regring+maccept` | 6194 | 3688 | 3670 | 294 |

In screening (8 rounds of 0.5 s) `skip` (`SEND` without a completion), `recv` and `direct` (ring `RECV`), and `link`
(`RECV` linked behind the `SEND`) were mostly slower, by up to 56% at 64 connections.

- **No pattern is 10% below `reread` at two loads, so the stop rule holds: no ring of our own.** The best, `park`, is 5
  to 9% lower at 16 connections and not at the others.
- The read right after a `SEND` nearly always finds the next request (37 of 1037 reads per 1000 requests were empty).
  `skip` gives that up, which fits its result.

### v0.1.0: after the phase 5b review fixes, commit afb2dad

`prev` is 9093064, phase 5b before its review.

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     blud         14  6174 [5071-7700]         161923 [129841-197183]           164     1.00  103
3 16 1     blud-again   14  6150 [5329-6844]         161750 [146075-187626]           167     1.00  103
3 16 1     prev         14  6240 [4982-6801]         159740 [147014-200670]           181     1.00  103
3 16 1     rival        14  7827 [6926-10618]        127729 [94157-144343]            192     1.00  103
3 256 1    blud         14  3874 [3171-6166]         256328 [162125-310818]           1498    1.00  103
3 256 1    blud-again   14  4822 [3353-8237]         204364 [121382-298134]           2007    0.99  103
3 256 1    prev         14  3898 [3097-10740]        254680 [90423-322784]            1666    0.99  103
3 256 1    rival        14  6083 [5658-7159]         162240 [137655-176677]           2358    0.99  103
3 64 1     blud         14  3738 [3442-4655]         267138 [214768-290502]           388     1.00  103
3 64 1     blud-again   14  3574 [3324-4399]         278122 [224007-300795]           358     1.00  103
3 64 1     prev         14  3802 [3334-9834]         261168 [101660-299882]           438     1.00  103
3 64 1     rival        14  6977 [6679-9258]         142478 [107992-147555]           772     1.00  103
3 64 16    blud         14  303 [273-422]            3276957 [2370594-3661757]        491     1.00  103
3 64 16    blud-again   14  306 [263-389]            3249240 [2568959-3804708]        539     1.00  103
3 64 16    prev         14  286 [255-636]            3520320 [1572006-3925571]        457     1.00  103
3 64 16    rival        14  537 [461-724]            1835659 [1381508-2170541]        916     1.00  103
```

At depth 16 `blud` was about 6% above `prev`, so that load ran again in another order:

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 16 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 16    prev         16  306 [266-510]            3274756 [1932895-3758017]        560     1.00  103
3 64 16    blud         16  314 [277-422]            3188470 [2371595-3610986]        513     1.00  103
3 64 16    prev-again   16  312 [272-584]            3178692 [1737597-3678710]        590     1.00  103
3 64 16    blud-again   16  348 [270-509]            2898848 [1936135-3699422]        618     1.00  103
```

The fastest rounds of both are within 2%, but the medians of `blud` are again the higher ones. So a cost of a few percent
at depth 16 is possible and not settled. The fixes stay: they bound what one client can take from the others. Against
`pkg/http` the distance holds: about 46 to 49% less at 64 connections, about 44% less at depth 16 and 21% less at 16
connections.

### Phase 5b, commit 9093064

`prev` is 52c595f (phase 5 after its review).

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     blud         14  6772 [6142-8429]         147622 [118618-164322]           190     1.00  103
3 16 1     blud-again   14  6555 [6097-8669]         152524 [115329-163980]           180     1.00  103
3 16 1     prev         14  6271 [5858-7173]         158757 [139370-170666]           178     1.00  103
3 16 1     rival        14  8228 [7828-9422]         121068 [106113-125881]           202     1.00  103
3 256 1    blud         14  4458 [3749-7436]         224230 [132537-266701]           2144    1.00  103
3 256 1    blud-again   14  4024 [3353-7657]         246956 [130568-298165]           1797    1.00  103
3 256 1    prev         14  3979 [3345-8531]         251369 [115525-298873]           2481    1.00  103
3 256 1    rival        14  6778 [6267-9132]         146026 [107913-157750]           2750    0.99  103
3 64 1     blud         14  4222 [3487-5064]         235817 [197426-286693]           448     1.00  103
3 64 1     blud-again   14  4100 [3529-7316]         243856 [136664-283282]           468     1.00  103
3 64 1     prev         14  4010 [3391-5414]         250437 [182028-294874]           510     1.00  103
3 64 1     rival        14  7740 [7086-9418]         130574 [106153-141099]           820     1.00  103
3 64 16    blud         14  305 [269-363]            3276987 [2752930-3657228]        535     1.00  103
3 64 16    blud-again   14  305 [284-404]            3279142 [2512642-3515717]        570     1.00  103
3 64 16    prev         14  324 [272-440]            3069123 [2249605-3622578]        690     1.00  103
3 64 16    rival        14  478 [452-772]            2075440 [1313498-2213178]        972     1.00  103
```

At 16 connections `blud` was 5 to 8% above `prev`, more than its own two rows differ. So that load ran again, 20 rounds
in another order:

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 20 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     prev         20  6482 [5608-10972]        154224 [91113-178270]            174     1.00  103
3 16 1     blud         20  6573 [6035-8241]         152107 [121314-165662]           173     1.00  103
3 16 1     prev-again   20  6608 [5721-8909]         149960 [112231-174748]           182     1.00  103
3 16 1     blud-again   20  6566 [5872-8253]         152798 [121134-170264]           176     1.00  103
```

There the four rows mix: no cost of phase 5b on `/` was found. The machine was slower in this session than for the
tables below, for every server, so compare within a table only.

### Phases 4 and 5, commit fa488bb

`prev` is 97d23d9 (phase 3 after its review), `phase2` is d4be1f4, `helpers` is the same binary with helper threads.
`/big` was measured with 97d23d9, after the rival got `http.Body.Bytes`, and replaces the older `/big` comparison.

```text
## phase 5, direct path
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         14  3599 [3228-5294]         273868 [191551-314154]           314     1.00  103
3 64 1     blud-again   14  3470 [3228-3762]         286090 [265785-305344]           288     1.00  103
3 64 1     helpers      14  4013 [3225-5954]         247430 [167910-309977]           383     1.00  103
3 64 1     prev         14  3537 [3042-5221]         281990 [191508-323970]           326     1.00  103
3 64 1     phase2       14  3786 [3071-9623]         264089 [105379-320966]           378     1.00  103
3 64 16    blud         14  270 [259-294]            3703809 [3370264-3854888]        405     1.00  103
3 64 16    blud-again   14  272 [246-475]            3703818 [2132706-4012620]        420     1.00  103
3 64 16    helpers      14  292 [257-518]            3425876 [1928073-3885802]        480     1.00  103
3 64 16    prev         14  293 [251-567]            3415116 [1761909-3984541]        396     1.00  103
3 64 16    phase2       14  290 [244-381]            3445662 [2625462-4095374]        480     1.00  103
## phase 3 again, /big
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /big
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 16 1     blud         14  22086 [19989-23736]      44885 [41519-49303]              494     0.99  102510
3 16 1     blud-again   14  21568 [18956-23126]      46031 [42613-51990]              475     0.99  102510
3 16 1     rival        14  27267 [26155-31482]      36493 [31299-38079]              606     0.99  102506
3 64 1     blud         14  22500 [19510-25431]      42794 [37064-50511]              1710    0.96  102510
3 64 1     blud-again   14  22480 [19900-23737]      42568 [39111-49525]              1758    0.96  102510
3 64 1     rival        14  26271 [25810-27364]      36286 [34770-37401]              2590    0.96  102506
## phase 4, two cores
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0-1, client cpus 2-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
2 16 1     blud2        14  4592 [3883-6376]         421410 [306901-479250]           96      1.94  103
2 16 1     blud2-again  14  4502 [4108-5389]         434602 [365678-468885]           94      1.97  103
2 16 1     blud1        14  5412 [4796-5908]         184931 [169222-208446]           148     1.00  103
2 16 1     rival2       14  6060 [5794-7035]         328488 [282182-342634]           98      1.99  103
2 256 1    blud2        14  2932 [2800-4102]         678762 [487465-707176]           743     2.00  103
2 256 1    blud2-again  14  2923 [2831-3789]         686508 [523994-706427]           934     2.00  103
2 256 1    blud1        14  3070 [2855-7584]         324252 [129945-349887]           946     0.99  103
2 256 1    rival2       14  3611 [3514-4125]         551376 [481169-568983]           657     2.00  103
2 64 1     blud2        14  3275 [3113-4222]         606954 [470273-642331]           209     2.00  103
2 64 1     blud2-again  14  3228 [3114-4225]         615090 [459764-642103]           198     2.00  103
2 64 1     blud1        14  3156 [3008-5185]         313298 [192818-332334]           356     1.00  103
2 64 1     rival2       14  4109 [3720-5449]         484863 [364332-537315]           222     2.00  103
2 64 16    blud2        14  270 [264-318]            7366659 [6291744-7588641]        208     2.00  103
2 64 16    blud2-again  14  278 [263-308]            7177391 [6482584-7538456]        234     2.00  103
2 64 16    blud1        14  241 [222-592]            4151079 [1663623-4448443]        300     1.00  103
2 64 16    rival2       14  436 [406-605]            4585424 [3304732-4922599]        347     2.00  103
## phase 5, neighbours
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0-1, client cpus 2-3, 14 rounds of 0.7s, path /, also 16 /slow/5
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
2 64 1     w16          14  6680 [5516-8483]         287760 [228971-351089]           5120    1.94  103
2 64 1     w16+         14  -                        1916 [1714-2307]                 17536   1.50  103
2 64 1     w64          14  7700 [7149-8848]         242358 [211472-268580]           4992    1.93  103
2 64 1     w64+         14  -                        2596 [2242-2971]                 12160   1.50  103
2 64 1     helpers      14  3546 [3357-4525]         561268 [441892-595426]           236     1.99  103
2 64 1     helpers+     14  -                        2967 [2945-2990]                 6272    1.56  103
## phase 5, no neighbours
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0-1, client cpus 2-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
2 64 1     helpers      14  3328 [3165-3891]         600898 [510241-631790]           202     2.00  103
2 64 1     plain2       14  3345 [3208-3972]         593968 [496103-623320]           205     2.00  103
## phase 5, /pass
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0-1, client cpus 2-3, 14 rounds of 0.7s, path /pass
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
2 64 1     helpers      14  9540 [8028-11090]        208858 [179007-247299]           532     2.00  103
```

A second look at `helpers` at 64 connections, because the first table showed a distance:

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 20 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  cores reply bytes
3 64 1     blud         20  3369 [3025-6074]         296319 [166954-321113]           276     1.00  103
3 64 1     helpers      20  3434 [3097-4451]         291120 [224614-322866]           297     1.00  103
3 64 1     blud-again   20  3346 [3097-5322]         299899 [187851-322876]           274     1.00  103
```

- **Two workers on two cores** (phase 4): less median CPU than two shards of `pkg/http` at all four loads, 19 to 25%
  at depth 1 and about 37% at depth 16. The exit test holds. At 256 connections the rival has the lower p99 (657
  against 743 and 934 us).
- **Two workers against one**: about 14% more CPU per request at depth 16, under the 20% of the stop rule.
- **Direct path** (phase 5): a server without helpers is within the noise of `prev`. With 4 helper threads started and
  unused, about 2% more at 64 connections in the 20-round run, and nothing visible with two workers.
- **Neighbours**: beside 16 connections on a 5 ms route, `/` has a p99 of 236 us with helpers, against 202 without the
  neighbours and about 5 ms with 16 or 64 blocking workers. The slow route reached 2967 replies per second.
- **Handing a request over** costs about 6 us of CPU (`/pass` 9540 against `/` 3328 ns), twice what the screening said.
- **100 KB replies** with `write`: 14 to 21% less CPU than the rival.

### Phase 3 candidates, commit 657565c

Each table compares one change (`blud`, and again as `blud-again`) with the tree before it (`prev`). Table 5 is the
final tree against phase 2. Release defaults. The binaries of tables 1 to 4 lack the phase 2 review fixes.

```text
## 1 json_of
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /json
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 1     blud         14  5122 [4222-7529]         196654 [134630-233418]           569     1267
3 64 1     blud-again   14  4978 [4483-9073]         199401 [110194-223020]           621     1267
3 64 1     prev         14  5330 [4815-8037]         187600 [124405-207647]           612     1261
3 64 1     rival        14  7427 [6899-9768]         134268 [103818-143347]           905     1261
3 64 16    blud         14  1392 [1249-1593]         717755 [618604-800649]           2151    1267
3 64 16    blud-again   14  1414 [1215-1973]         707362 [506694-822716]           2048    1267
3 64 16    prev         14  1808 [1657-2749]         549456 [368825-603484]           2735    1261
3 64 16    rival        14  2019 [1931-2814]         493533 [355316-513368]           2899    1261
## 2 pool
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /big
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  25038 [23592-28605]      39591 [34951-42054]              604     102506
3 16 1     blud-again   14  25134 [22563-28350]      39212 [35265-43674]              620     102506
3 16 1     prev         14  26576 [23514-41187]      37351 [23925-41911]              647     102506
3 16 1     rival        14  28312 [26721-32222]      34776 [30586-36430]              680     102506
3 64 1     blud         14  25485 [21808-34065]      38334 [28510-45842]              2234    102506
3 64 1     blud-again   14  26738 [20950-31461]      36322 [28602-46356]              2347    102506
3 64 1     prev         14  26626 [23965-29030]      36445 [32467-41121]              2402    102506
3 64 1     rival        14  28001 [26458-36438]      34485 [26651-36252]              2834    102506
## 3 write
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /big
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  23574 [21181-27473]      41500 [35346-46528]              548     102510
3 16 1     blud-again   14  22941 [20955-29088]      43186 [33384-47021]              578     102510
3 16 1     prev         14  24829 [23323-31186]      39688 [31596-42251]              606     102506
3 16 1     rival        14  30184 [27568-44663]      32654 [21744-35551]              696     102506
3 64 1     blud         14  23127 [20139-26810]      41988 [34625-48927]              1951    102510
3 64 1     blud-again   14  23726 [20570-31967]      40330 [29936-47904]              1950    102510
3 64 1     prev         14  26214 [23147-40210]      36314 [23443-41951]              2098    102506
3 64 1     rival        14  28792 [27130-32797]      33882 [29175-35585]              2837    102506
## 4 Req.json
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /json
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 16    blud         14  1554 [1406-2724]         638908 [361811-711157]           2488    103
3 64 16    blud-again   14  1587 [1417-2703]         633910 [369868-695443]           2414    103
3 64 16    prev         14  1605 [1427-2453]         622482 [407598-700374]           2395    103
3 64 16    rival        14  4057 [3457-5657]         242173 [174198-289174]           4095    103
## 5 GET / regression
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 64 1     blud         14  3802 [3483-5658]         264846 [176723-287043]           408     103
3 64 1     blud-again   14  3940 [3459-6278]         253800 [161542-293222]           372     103
3 64 1     prev         14  3850 [3405-7738]         261880 [129209-293616]           390     103
3 64 16    blud         14  297 [258-704]            3387448 [1399905-3826724]        494     103
3 64 16    blud-again   14  283 [251-608]            3513540 [1620218-3976987]        462     103
3 64 16    prev         14  292 [259-401]            3371430 [2491821-3865437]        499     103
```

| # | Change | Result | Decision |
|---|---|---|---|
| 1 | `json_of` | 1392 and 1414 against 1808 ns at depth 16. Inside the overlap at depth 1 | kept |
| 2 | 1 MiB reply buffers kept | about 6% less at 16 connections, inside the noise at 64. `/big` no longer allocates per request | kept, mainly for rule 6 |
| 3 | `write` | lower at both loads, 5 to 8% at 16 connections and 9 to 12% at 64 | kept |
| 4 | `Req.json` on the body slice | inside the noise against decoding a copy | kept as the simpler code, no speed claim |
| 5 | `GET /` against phase 2 | inside the noise | no regression |

Against `pkg/http`, median CPU per request: JSON replies about 30% less at depth 16, 100 KB replies about 20% less with
`write`, and `POST /json` with 1.1 KB about 60% less at depth 16. Every `/json` and `write` reply of Blud is up to 6
bytes longer, because its length is padded.

### Phase 2 against phase 1 and `pkg/http`, commit d4be1f4

Release defaults for all Blood servers. `prev` is the phase 1 binary after its review fixes (4980563). `blud-again` is
`blud` under a second name. Both Blood servers hold the same 40-route table. Command: PLAN.md, "Benchmark plan".

```text
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     floor        14  5842 [5441-7515]         170194 [133032-184014]           167     103
3 16 1     blud         14  5845 [5397-6091]         172279 [163604-185248]           156     103
3 16 1     blud-again   14  5791 [5356-6597]         172636 [151554-189313]           158     103
3 16 1     prev         14  5870 [5309-6651]         171612 [150318-185635]           166     103
3 16 1     rival        14  7230 [6601-9591]         138323 [104249-151475]           180     103
3 256 1    floor        14  4294 [2820-10315]        229566 [94159-349417]            1962    103
3 256 1    blud         14  4680 [2889-6945]         210545 [141903-341082]           1854    103
3 256 1    blud-again   14  3850 [3012-9435]         260469 [104460-327199]           1896    103
3 256 1    prev         14  4076 [3013-13175]        247088 [74804-331880]            1679    103
3 256 1    rival        14  5964 [5625-7656]         167646 [130553-178595]           2167    103
3 64 1     floor        14  3483 [3096-5249]         287048 [187769-322895]           324     103
3 64 1     blud         14  3498 [3234-4781]         281680 [209120-309162]           354     103
3 64 1     blud-again   14  3576 [3119-4285]         277592 [233343-319193]           329     103
3 64 1     prev         14  3533 [3106-5550]         285180 [180146-317255]           344     103
3 64 1     rival        14  6675 [6466-8934]         149786 [111907-154627]           738     103
3 64 16    floor        14  276 [248-615]            3631673 [1625764-4037642]        436     103
3 64 16    blud         14  271 [255-475]            3673560 [2106134-3955354]        444     103
3 64 16    blud-again   14  296 [251-466]            3375054 [2113347-3924997]        477     103
3 64 16    prev         14  266 [253-379]            3753654 [2637498-3945041]        446     103
3 64 16    rival        14  548 [504-751]            1835542 [1311930-1954105]        894     103
--- LOAD_PATH=/users/42/posts/7
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s, path /users/42/posts/7
load       name          n  cpu ns/request           requests/s                       p99 us  reply bytes
3 16 1     blud         14  5724 [5204-6571]         173866 [152156-192100]           148     102
3 16 1     blud-again   14  5750 [5370-6316]         173544 [158303-188850]           148     102
3 16 1     rival        14  7444 [6721-10015]        133698 [99829-148757]            187     102
3 256 1    blud         14  5124 [3014-9274]         195115 [106273-331669]           1915    102
3 256 1    blud-again   14  5312 [2944-7860]         188373 [127202-339613]           1901    102
3 256 1    rival        14  6198 [5496-7968]         162078 [123680-179320]           2109    102
3 64 1     blud         14  3718 [3123-6005]         269031 [166472-320117]           346     102
3 64 1     blud-again   14  3556 [3256-5502]         281170 [179124-307027]           312     102
3 64 1     rival        14  6872 [6592-8162]         145540 [122488-151655]           728     102
3 64 16    blud         14  302 [277-388]            3312645 [2580078-3604339]        454     102
3 64 16    blud-again   14  306 [276-467]            3264449 [2110284-3622153]        450     102
3 64 16    rival        14  663 [616-746]            1500006 [1340817-1600524]        1001    102
```

- The exit test holds: lower median CPU per request than the rival at every load and on both paths, and `GET /` is
  within the noise of phase 1.
- At 256 connections the ranges overlap and two runs of the same binary differ by 20% on `/`. No ratio is quoted there.

### Phase 1 against `pkg/http`, commit dda2bfb

Blood 0.0.30, `blood build` release defaults for both servers, no extra flags. `blud-again` is the same binary under a
second name: the distance between the two rows is noise. Every reply is 103 bytes.

```text
$ bench/run.sh 14 0.7 "3 16 1;3 64 1;3 256 1;3 64 16" "floor=/tmp/blud/probe poll %P" \
    "blud=/tmp/blud/app_p1 %P 1" "blud-again=/tmp/blud/app_p1 %P 1" "rival=/tmp/blud/rival %P"
Intel(R) Xeon(R) Processor @ 2.30GHz, 4 cpus, Linux 6.18.44-fc-v5796, server cpus 0, client cpus 1-3, 14 rounds of 0.7s
load       name          n  cpu ns/request           requests/s                       p99 us
3 16 1     floor        14  5812 [5114-6798]         172010 [149173-195500]           151
3 16 1     blud         14  5622 [5395-7239]         178294 [138125-182897]           154
3 16 1     blud-again   14  5720 [5344-5997]         174020 [166722-187090]           152
3 16 1     rival        14  6886 [6445-8289]         144212 [120619-155132]           172
3 256 1    floor        14  4282 [2908-6492]         233728 [151988-343775]           1798
3 256 1    blud         14  5206 [3080-6468]         192710 [152468-329261]           1898
3 256 1    blud-again   14  5136 [2869-11056]        190470 [89142-343508]            1868
3 256 1    rival        14  5822 [5614-6536]         170793 [150781-176465]           2076
3 64 1     floor        14  3446 [3062-8666]         290128 [115379-326531]           328
3 64 1     blud         14  3610 [3154-6219]         273195 [160776-312459]           418
3 64 1     blud-again   14  3418 [3226-4081]         291546 [241509-309889]           297
3 64 1     rival        14  6574 [6215-6988]         151374 [141024-158565]           690
3 64 16    floor        14  255 [231-332]            3914066 [3056490-4332556]        399
3 64 16    blud         14  270 [235-352]            3698398 [2843532-4196099]        451
3 64 16    blud-again   14  273 [243-374]            3635604 [2638390-4108054]        396
3 64 16    rival        14  536 [470-574]            1846812 [1757646-2095124]        882
```

- Median CPU per request, Blud against the rival: about half at 64 connections, with and without pipelining, and 17%
  less at 16 connections.
- At 256 connections the median is 11% lower, but the ranges overlap widely. Treat that one as weak.
- Blud is within about 6% of the C floor except at 256 connections. There is little user-space time left to win with
  this reply, so the socket pattern is now most of the cost.

### C probe, earlier machine

A reference for what the kernel costs. Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44,
loopback, server on CPU 0, client on CPUs 1-3, `cc -O2`, before the first commit, 12 interleaved rounds of 0.7 s:
pattern `reread` takes 5880 ns CPU per request [5283-14564] at 64 connections and 442 ns [397-654] with 16 pipelined.
Full table and command: ARCHITECTURE.md section 1.

Spread between rounds is up to 2-3x on this shared machine. Treat any single run as noise.
