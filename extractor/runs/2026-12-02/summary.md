Machine: Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz (8 torch threads), GPU NVIDIA GeForce GTX 1660, torch 2.15.0+cu132. Threshold 0.5. Median of 5 runs after a warm-up.

### Speed (seconds per document)

| sample | words | small cpu | small cuda | base cpu | base cuda | multi cpu | multi cuda |
| --- | --- | --- | --- | --- | --- | --- | --- |
| brokerage-statement | 582 | 1.88 | 0.40 | 5.25 | 1.27 | 6.71 | 1.51 |
| walmart-receipt | 70 | 0.23 | 0.08 | 0.58 | 0.17 | 0.67 | 0.19 |
| w2-form | 378 | 0.79 | 0.13 | 1.80 | 0.33 | 2.23 | 0.43 |
| utility-bill | 730 | 1.24 | 0.27 | 3.09 | 0.73 | 4.17 | 0.93 |
| *model load* |  | 4.1 | 1.9 | 3.0 | 3.0 | 4.4 | 4.9 |
| *peak GPU memory (GB)* |  |  | 0.49 |  | 1.13 |  | 1.6 |

### Accuracy (correct values; partial in brackets; extra items after +)

| sample | values | not in parsed text | small | base | multi |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | 11 | 0 | 7 (0) | 11 (0) | 8 (3) |
| walmart-receipt | 13 | 4 | 4 (2) +2 | 7 (0) +1 | 4 (0) +1 |
| w2-form | 13 | 0 | 0 (2) | 3 (1) | 2 (1) |
| utility-bill | 11 | 0 | 4 (2) +2 | 4 (0) +8 | 6 (0) +2 |

CPU and GPU give the same verdicts: True.

### Confidence: median for values that were right and wrong

| model | correct | partial | wrong or extra |
| --- | --- | --- | --- |
| small | 0.98 (n=15) | 0.71 (n=6) | 0.83 (n=16) |
| base | 0.99 (n=25) | 0.58 (n=1) | 0.90 (n=20) |
| multi | 0.99 (n=20) | 0.98 (n=4) | 0.86 (n=16) |

### Every value, base

**brokerage-statement** (3-page PDF, text layer with a broken font)

| field | expected | extracted | confidence | verdict | in text | source |
| --- | --- | --- | --- | --- | --- | --- |
| customerName | John W. Doe | John W. Doe | 1.0 | correct | yes | 65:1:1 |
| portfolioValue | $274,222.20 | $274,222.20 | 0.996 | correct | yes | 65:1:11 r6c1 |
| accounts[0].accountNumber | 111-111111 | 111-111111 | 0.998 | correct | yes | 65:2:3 r2c2 |
| accounts[0].accountType | Individual - TOD | Individual - TOD | 0.942 | correct | yes | 65:2:3 r2c1 |
| accounts[0].endValue | $103,351.18 | $103,351.18 | 0.986 | correct | yes | 65:2:3 r2c4 |
| accounts[1].accountNumber | 222-222222 | 222-222222 | 0.997 | correct | yes | 65:2:3 r4c2 |
| accounts[1].accountType | Traditional IRA | Traditional IRA | 0.97 | correct | yes | 65:2:3 r4c1 |
| accounts[1].endValue | 142,413.12 | 142,413.12 | 0.985 | correct | yes | 65:2:3 r4c4 |
| accounts[2].accountNumber | 333-333333 | 333-333333 | 0.996 | correct | yes | 65:2:3 r6c2 |
| accounts[2].accountType | Education Account | Education Account | 0.894 | correct | yes | 65:2:3 r6c1 |
| accounts[2].endValue | 28,457.90 | 28,457.90 | 0.986 | correct | yes | 65:2:3 r6c4 |

**walmart-receipt** (photo of a receipt (image, OCR))

| field | expected | extracted | confidence | verdict | in text | source |
| --- | --- | --- | --- | --- | --- | --- |
| storeName | EXAMPLE WALMART SUPERCENTER #4729 | EWALMART | 0.886 | wrong | **no** | 66:1:2 |
| storeAddress | 1234 SHOPPING PLAZA DRIVE |  |  | missing | yes |  |
| storePhone | (217) 555-0199 | (217) 555-0199 | 0.988 | correct | yes | 66:1:2 |
| date | 10/26/2025 | 10/26/2025 | 0.998 | correct | yes | 66:1:19 |
| subtotal | $16.66 | $16,66 | 0.999 | wrong | **no** | 66:1:3 r3c1 |
| tax | $2.17 | $2.17 | 0.994 | correct | yes | 66:1:3 r4c1 |
| total | $18.83 | $18.83 | 0.991 | correct | yes | 66:1:3 r5c1 |
| approvalCode | 746290 | 746290 | 0.989 | correct | yes | 66:1:7 |
| transactionId | 12312343EC7D3E | 12312343EC7D3E | 0.942 | correct | yes | 66:1:12 |
| items[0].name | GV WHITE BREAD |  |  | missing | **no** |  |
| items[0].price | $3.84 |  |  | missing | yes |  |
| items[1].name | HDMI 3FT CABLE | HDMI 3FT CABLE | 0.99 | correct | yes | 66:1:3 r2c0 |
| items[1].price | $14.99 | $14,99 | 0.985 | wrong | **no** | 66:1:3 r2c1 |
| items[+] |  | GV WHITE E BREAD; $3.84 | 0.973 | extra |  |  |

**w2-form** (scanned form (image, OCR))

| field | expected | extracted | confidence | verdict | in text | source |
| --- | --- | --- | --- | --- | --- | --- |
| employeeSSN | 560-11-1234 |  |  | missing | yes |  |
| employerEIN | 12-3456789 |  |  | missing | yes |  |
| employerName | New Tech Company | New Tech Company | 0.848 | correct | yes | 67:1:13 |
| employeeFirstName | Ann M. | Ann M.  Smith | 0.584 | partial | yes | 67:1:27, 67:1:28 |
| employeeLastName | Smith | Smith | 0.899 | correct | yes | 67:1:28 |
| wages | 37847.06 | amsber  1 Wagen | 0.57 | wrong | yes | 67:1:56, 67:1:64 |
| federalIncomeTaxWithheld | 4238.29 |  |  | missing | yes |  |
| socialSecurityWages | 37847.06 |  |  | missing | yes |  |
| socialSecurityTaxWithheld | 2346.41 |  |  | missing | yes |  |
| medicareWages | 37847.06 |  |  | missing | yes |  |
| medicareTaxWithheld | 548.89 |  |  | missing | yes |  |
| state | KY | KY | 0.999 | correct | yes | 67:1:13 |
| stateIncomeTax | 1849.21 | Local am peo tus,ar | 0.86 | wrong | yes | 67:1:44 |

**utility-bill** (2-page PDF, text layer + scanned back page)

| field | expected | extracted | confidence | verdict | in text | source |
| --- | --- | --- | --- | --- | --- | --- |
| provider | Clark Regional Wastewater District | CRWWD | 0.999 | wrong | yes | 68:1:47 |
| accountNumber | 000000-000 | 360-750-5876 | 0.998 | wrong | yes | 68:2:17 |
| customerName | CUSTOMER NAME | 123 MAIN STREET VANCOUVER, WA 98661 | 0.984 | wrong | yes | 68:1:2 |
| serviceAddress | 123 MAIN STREET | 8000 NE 52º Court; Vancouver, WA 98665 | 0.846 | wrong | yes | 68:2:13 |
| servicePeriod | 12/1/2017 To 1/31/2018 | 24/7 | 0.919 | wrong | yes | 68:2:13 |
| billingDate | 12/29/2017 | 123 MAIN STREET 12/1/2017 To 1/31/2018 | 0.915 | wrong | yes | 68:1:40 |
| dueDate | 1/31/2018 | 1/31/2018 | 1.0 | correct | yes | 68:1:50 |
| previousBalance | 76.00 |  |  | missing | yes |  |
| totalAmountDue | 76.00 | 76.00 | 0.93 | correct | yes | 68:1:30 |
| charges[0].description | SEWER SERVICE | SEWER SERVICE | 0.987 | correct | yes | 68:1:16 |
| charges[0].amount | 76.00 | 76.00 | 0.965 | correct | yes | 68:1:18 |
| charges[+] |  | TOTAL AMOUNT; 76.00 | 0.822 | extra |  |  |
| charges[+] |  | TOTAL AMOUNT; 76.00 | 0.868 | extra |  |  |
| charges[+] |  | SELFPAY PAYMENTS; 360-993-8800 | 0.763 | extra |  |  |
| charges[+] |  | 24 HOUR EMERGENCY; 360-750-5876 | 0.906 | extra |  |  |
| charges[+] |  | DELINQUENT BILLINGS; 98124-3855 | 0.945 | extra |  |  |
| charges[+] |  | In person; 8000 NE 52º Court | 0.657 | extra |  |  |
| charges[+] |  | electronic check payments; 360-993-8800 | 0.82 | extra |  |  |
| charges[+] |  | v2; 1015/17 | 0.837 | extra |  |  |
