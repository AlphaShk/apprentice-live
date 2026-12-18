# run.ps1 for 'book_invoice': Book invoice
#
# Written from one demonstration of the task. No model runs here: the same record always gives
# the same keystrokes. Values arrive already converted to what the screen expects; each write
# is read back, and a window nobody taught stops the run.
#
# Application: window 'FIBU-EINGANG 2.3 - Mandant 001', process FibuEingang
# Taught:   2026-12-18T13:48:05Z
# Compiled: 2026-12-18T13:48:05Z
#
# Incoming field  Screen field                           Conversion
# supplier_no     LiefNr (Text1)                         as is
# supplier_name   LiefNr (filled in by the app) (Text2)  as is (cross-check, not typed)
# invoice_no      BelegNr (Text3)                        as is
# invoice_date    BelDat (Text4)                         date YYYY-MM-DD -> DD.MM.YYYY
# net_amount      Netto (Text5)                          number -> 1234,50 style
# vat_rate        USt (Combo1)                           lookup (4 values)
# gross_amount    Brutto (Text6)                         number -> 1.234,50 style (cross-check, not typed)
# payment_terms   ZlgBed (Combo2)                        lookup (1 value)
# cost_center     KSt (Text7)                            as is
# iban            IBAN (Text8)                           as is
# description     Text (Text9)                           as is
# payment_block   Zlg.sperre (Check1)                    yes/no -> check box
# Accepted and ignored: currency
#
# Ends as: ok | rejected | needs_review | error

param([Parameter(Mandatory)][string]$RecordPath, [string]$ResultPath = '')
$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot '..\..\guest\LegacyUI.psm1')
$record = Get-Content -Raw -Encoding UTF8 $RecordPath | ConvertFrom-Json ; $v = $record.values
Set-UiAnswers $record.answers

Invoke-UiRun -ResultPath $ResultPath -Body {
    $app = Connect-LegacyApp -ProcessName 'FibuEingang' -ExePath 'C:\apprentice\guest\dist\FibuEingang.exe'
    Clear-UiDialogs $app
    # The status line before the first step: only a change from it counts as done.
    $before = Get-UiValue (Find-UiControl $app -Id 'StatusBar1' -Type StatusBar)

    # 1. press Neu F2
    Invoke-UiButton $app -Id 'Command1' -Type Button -Label 'Neu F2'

    # 2. LiefNr <- supplier_no (as is)
    Set-UiText $app -Id 'Text1' -Type Edit -Value $v.supplier_no -Label 'LiefNr'

    # 3. key TAB: leave the field (the app fills in other fields when this one is left, and the next step checks them)
    Send-UiKey $app 'TAB'

    # 4. LiefNr (filled in by the app) =? supplier_name (cross-check, not typed)
    if ($null -ne $v.supplier_name) { Assert-UiValue $app -Id 'Text2' -Type Edit -Expected $v.supplier_name -Label 'LiefNr (filled in by the app)' -Field 'supplier_name' }

    # 5. BelegNr <- invoice_no (as is)
    Set-UiText $app -Id 'Text3' -Type Edit -Value $v.invoice_no -Label 'BelegNr'

    # 6. BelDat <- invoice_date (date YYYY-MM-DD -> DD.MM.YYYY)
    Set-UiText $app -Id 'Text4' -Type Edit -Value $v.invoice_date -Label 'BelDat'

    # 7. Netto <- net_amount (number -> 1234,50 style)
    Set-UiText $app -Id 'Text5' -Type Edit -Value $v.net_amount -Label 'Netto'

    # 8. USt <- vat_rate (lookup (4 values))
    Select-UiOption $app -Id 'Combo1' -Type ComboBox -Value $v.vat_rate -Label 'USt'

    # 9. key TAB: leave the field (the app fills in other fields when this one is left, and the next step checks them)
    Send-UiKey $app 'TAB'

    # 10. Brutto =? gross_amount (cross-check, not typed)
    if ($null -ne $v.gross_amount) { Assert-UiValue $app -Id 'Text6' -Type Edit -Expected $v.gross_amount -Label 'Brutto' -Field 'gross_amount' }

    # 11. ZlgBed <- payment_terms (lookup (1 value))
    Select-UiOption $app -Id 'Combo2' -Type ComboBox -Value $v.payment_terms -Label 'ZlgBed'

    # 12. KSt <- cost_center (as is)
    Set-UiText $app -Id 'Text7' -Type Edit -Value $v.cost_center -Label 'KSt'

    # 13. IBAN <- iban (as is)
    Set-UiText $app -Id 'Text8' -Type Edit -Value $v.iban -Label 'IBAN'

    # 14. Text <- description (as is)
    Set-UiText $app -Id 'Text9' -Type Edit -Value $v.description -Label 'Text'

    # 15. Zlg.sperre <- payment_block (yes/no -> check box)
    if ($null -ne $v.payment_block) { Set-UiCheck $app -Id 'Check1' -Type CheckBox -Value $v.payment_block -Label 'Zlg.sperre' }

    # 16. press Buchen F10
    Invoke-UiButton $app -Id 'Command2' -Type Button -Label 'Buchen F10'

    # 17. the app asks 'Beleg buchen?': answer with Yes
    Confirm-UiDialog $app -Title 'FIBU-EINGANG' -TextLike 'Beleg buchen`?' -ButtonId '6' -ButtonName 'Yes'

    # Done when the app says so where it said so while being taught.
    Wait-UiSuccess $app -Id 'StatusBar1' -Type StatusBar -Pattern '^Beleg ([\d\-./]+) gebucht\.$' -Before $before
}
