# Scripted person: keys one invoice into FIBU-EINGANG with real mouse and keyboard input.
# Run inside the worker (apprentice guest exec) while a recording is active. The input goes
# through SendInput, so the recorder's low-level hooks see it as they would see a person.
# Clicks by coordinates are fine here, and only here: this script imitates a hand.
# Windows PowerShell 5.1 only, ASCII only (AGENTS.md).
#
#   tab    click New, type, Tab on; drop-downs with Home + Down x n + Tab; click Save, click Yes
#   mouse  click into every field, never Tab; open each drop-down and click its n-th item
#   keys   no mouse: F2, Tab, arrow keys, F10, Enter in the dialog
# Tempers (the selftest's names): hasty = tab -KeyDelayMs 5 -PauseMs 0,
# typos = tab -KeyDelayMs 180 -PauseMs 500 -Typos.
param(
    [string]$SupplierNo = '4711',
    [string]$InvoiceNo = 'RE-2026-1187',
    [string]$InvoiceDate = '03.12.2026',
    [string]$NetAmount = '1234,50',
    [int]$VatIndex = 0,
    [int]$TermsIndex = 2,
    [string]$CostCenter = '3100',
    [string]$Iban = 'AT611904300234573201',
    [string]$Description = 'Bauholz Dezember',
    [ValidateSet('tab', 'mouse', 'keys')][string]$Style = 'tab',
    [int]$KeyDelayMs = 25,
    [int]$PauseMs = 250,
    [switch]$Typos,
    [string]$ProcessName = 'FibuEingang'
)

$ErrorActionPreference = 'Stop'
Import-Module -Name (Join-Path $PSScriptRoot '..\LegacyUI.psm1') -DisableNameChecking

$script:App = Connect-LegacyApp $ProcessName
$script:NoMods = New-Object 'uint16[]' 0
# No hand presses two keys within a millisecond. The recorder aims a key at the control that
# has the focus when it is pressed; keys closer together than the app moves the focus (Tab,
# Home, Tab in 2 ms) land on the field before. 40 ms is still far inside the recorder's
# 250-400 ms between looks, which is what hasty is meant to beat.
$script:KeyGapMs = $PauseMs
if ($script:KeyGapMs -lt 40) { $script:KeyGapMs = 40 }
if ($script:KeyGapMs -gt 120) { $script:KeyGapMs = 120 }

function Wait-Pause {
    if ($PauseMs -gt 0) { Start-Sleep -Milliseconds $PauseMs }
}

function Send-HumanKey([string]$Name) {
    $code = Resolve-UiVirtualKey $Name
    if ($code -lt 0) { throw ("Unknown key '{0}'." -f $Name) }
    [ApprenticeNative]::Chord($script:NoMods, [uint16]$code)
    Start-Sleep -Milliseconds $script:KeyGapMs
}

function Send-HumanKeys([string]$Name, [int]$Times) {
    for ($i = 0; $i -lt $Times; $i++) { Send-HumanKey $Name }
}

function Invoke-HumanClickAt($Element) {
    $rect = $Element.Current.BoundingRectangle
    if ($rect.IsEmpty -or $rect.Width -le 0) {
        throw ("The control '{0}' has no place on the screen to click." -f [string]$Element.Current.AutomationId)
    }
    $x = [int]($rect.X + $rect.Width / 2)
    $y = [int]($rect.Y + $rect.Height / 2)
    [ApprenticeNative]::Click($x, $y)
    Start-Sleep -Milliseconds 350
}

function Invoke-HumanClick([string]$Id, [string]$Type) {
    $element = Find-UiControl $script:App -Id $Id -Type $Type
    Invoke-HumanClickAt $element
}

function Send-HumanText([string]$Text) {
    if ($Typos -and $Text.Length -ge 2) {
        $half = [int][math]::Floor($Text.Length / 2)
        [ApprenticeNative]::TypeText($Text.Substring(0, $half) + 'x', $KeyDelayMs)
        Wait-Pause
        Send-HumanKey 'BACKSPACE'
        [ApprenticeNative]::TypeText($Text.Substring($half), $KeyDelayMs)
    } else {
        [ApprenticeNative]::TypeText($Text, $KeyDelayMs)
    }
    Wait-Pause
}

# A text field: reach it (a click, or the Tab before it), type, and Tab on unless it is the last.
function Enter-HumanField([string]$Id, [string]$Text, [bool]$Last) {
    if ($Style -eq 'mouse') { Invoke-HumanClick $Id 'Edit' }
    Send-HumanText $Text
    if ($Style -ne 'mouse' -and -not $Last) {
        Send-HumanKey 'TAB'
        Wait-Pause
    }
}

# The opened list of a drop-down is a top-level window of class ComboLBox, not a child of the combo.
function Find-OpenedList {
    $deadline = (Get-Date).AddSeconds(3)
    while ((Get-Date) -lt $deadline) {
        foreach ($handle in @([ApprenticeNative]::TopWindows([int]$script:App.Id))) {
            try {
                $element = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$handle)
                if ([string]$element.Current.ClassName -eq 'ComboLBox') { return $element }
            } catch {
                # The list closed while it was being read.
            }
        }
        Start-Sleep -Milliseconds 80
    }
    throw 'The drop-down list did not open.'
}

function Select-HumanOption([string]$Id, [int]$Index) {
    if ($Style -eq 'mouse') {
        Invoke-HumanClick $Id 'ComboBox'
        $list = Find-OpenedList
        $isItem = New-Object System.Windows.Automation.PropertyCondition -ArgumentList @(
            [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
            [System.Windows.Automation.ControlType]::ListItem
        )
        $items = $list.FindAll([System.Windows.Automation.TreeScope]::Descendants, $isItem)
        if ($Index -ge $items.Count) {
            throw ("The drop-down '{0}' has {1} options; option {2} does not exist." -f $Id, $items.Count, $Index)
        }
        Invoke-HumanClickAt $items[$Index]
        return
    }
    Send-HumanKey 'HOME'
    Send-HumanKeys 'DOWN' $Index
    Wait-Pause
    Send-HumanKey 'TAB'
    Wait-Pause
}

function Find-DialogButton($Dialog, [string]$Id, [string[]]$Names) {
    foreach ($button in @($Dialog.Buttons)) {
        if ([string]$button.Id -eq $Id) { return $button }
    }
    foreach ($button in @($Dialog.Buttons)) {
        if ($Names -contains [string]$button.Name) { return $button }
    }
    throw ("The dialog '{0}' has no button '{1}'." -f $Dialog.Title, ($Names -join "' or '"))
}

# New entry
if ($Style -eq 'keys') { Send-HumanKey 'F2' } else { Invoke-HumanClick 'Command1' 'Button' }
Start-Sleep -Milliseconds 300

Enter-HumanField 'Text1' $SupplierNo $false
Enter-HumanField 'Text3' $InvoiceNo $false
Enter-HumanField 'Text4' $InvoiceDate $false
Enter-HumanField 'Text5' $NetAmount $false
Select-HumanOption 'Combo1' $VatIndex
Select-HumanOption 'Combo2' $TermsIndex
Enter-HumanField 'Text7' $CostCenter $false
Enter-HumanField 'Text8' $Iban $false
Enter-HumanField 'Text9' $Description $true

# Save, then answer the confirmation
if ($Style -eq 'keys') { Send-HumanKey 'F10' } else { Invoke-HumanClick 'Command2' 'Button' }
$dialog = Wait-UiDialog $script:App -TimeoutMs 4000
if ($null -eq $dialog) { throw 'The confirmation dialog did not appear after Save.' }
Start-Sleep -Milliseconds 300
if ($Style -eq 'keys') {
    Send-HumanKey 'ENTER'
} else {
    $yes = Find-DialogButton $dialog '6' @('Yes', 'Ja')
    Invoke-HumanClickAt $yes.Element
}

$bar = Find-UiControl $script:App -Id 'StatusBar1'
$status = ''
$deadline = (Get-Date).AddSeconds(4)
while ((Get-Date) -lt $deadline) {
    $status = [string](Get-UiValue $bar)
    if ($status -like '*gebucht*') { break }
    Start-Sleep -Milliseconds 100
}
Write-Output ('style {0}: status bar shows: {1}' -f $Style, $status)
