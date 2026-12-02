Machine: Intel(R) Core(TM) i7-10700 CPU @ 2.90GHz (8 torch threads), GPU None, torch 2.15.0+cu132. Threshold 0.5. Median of 5 runs after a warm-up.

### Speed (seconds per document)

| sample | words | small cpu | base cpu | multi cpu |
| --- | --- | --- | --- | --- |
| brokerage-statement | 582 | 1.85 | 5.24 | 6.84 |
| walmart-receipt | 70 | 0.23 | 0.58 | 0.66 |
| w2-form | 582 | 0.86 | 2.09 | 2.95 |
| utility-bill | 730 | 1.20 | 3.14 | 4.14 |
| *model load* |  | 4.4 | 3.4 | 7.0 |

### Accuracy (correct values; partial in brackets; extra items after +)

| sample | values | not in parsed text | small | base | multi |
| --- | --- | --- | --- | --- | --- |
| brokerage-statement | 11 | 0 | 7 (0) | 11 (0) | 8 (3) |
| walmart-receipt | 13 | 4 | 4 (2) +2 | 7 (0) +1 | 4 (0) +1 |
| w2-form | 13 | 0 | 0 (3) | 9 (2) | 2 (4) |
| utility-bill | 11 | 0 | 4 (2) +2 | 4 (0) +8 | 6 (0) +2 |

### Confidence: median for values that were right and wrong

| model | correct | partial | wrong or extra |
| --- | --- | --- | --- |
| small | 0.98 (n=15) | 0.70 (n=7) | 0.79 (n=18) |
| base | 0.99 (n=31) | 0.91 (n=2) | 0.91 (n=19) |
| multi | 0.99 (n=20) | 0.98 (n=7) | 0.91 (n=16) |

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

**w2-form** (W-2 image: the form three times side by side (OCR))

| field | expected | extracted | confidence | verdict | in text | source |
| --- | --- | --- | --- | --- | --- | --- |
| employeeSSN | XXX-XX-1234 | XXX-XX-1234 | 0.96 | correct | yes | 69:1:41 |
| employerEIN | XX-XXX5591 | XX-XXX5591 | 0.975 | correct | yes | 69:1:40 |
| employerName | UNIVERSITY OF PITTSBURGH | UNIVERSITY OF PITTSBURGH | 0.833 | correct | yes | 69:1:38 |
| employeeFirstName | ELIZABETH A | ELIZABETH | 0.937 | partial | yes | 69:1:84 |
| employeeLastName | DARLING | PITTSBURGH | 0.866 | wrong | yes | 69:1:84 |
| wages | 44629.35 | 44629.35 | 0.998 | correct | yes | 69:1:0 |
| federalIncomeTaxWithheld | 7631.62 | 7631.62 | 0.999 | correct | yes | 69:1:1 |
| socialSecurityWages | 48736.35 | 48736.35 | 0.998 | correct | yes | 69:1:2 |
| socialSecurityTaxWithheld | 3021.65 | 3021.65 | 0.967 | correct | yes | 69:1:8 |
| medicareWages | 48736.35 | 48736.35 | 0.997 | correct | yes | 69:1:13 |
| medicareTaxWithheld | 706.68 | 706.68 ⏎ p | 0.873 | partial | yes | 69:1:30, 69:1:31 |
| state | PA | PA | 0.977 | correct | yes | 69:1:37 |
| stateIncomeTax | 1467.72 |  |  | missing | yes |  |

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
