# Test helper: press a button in a native dialog window (UI Automation). Prints the dialog text and buttons.
#   powershell -NoProfile -File uia_click.ps1 -Hwnd 123456 -Button "Stop agents and quit"
param([long]$Hwnd, [string]$Button)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$e = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Hwnd)
$all = $e.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$idx = 0
foreach ($x in $all) {
  $n = $x.Current.Name
  if ($x.Current.ControlType -eq [System.Windows.Automation.ControlType]::Text) { "text '$n'" }
  if ($x.Current.ClassName -eq 'CCPushButton' -or $x.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button) {
    "button $idx '$n'"
    $ip = $null
    if ($n -eq $Button -and $x.Current.ClassName -ne 'CCPushButton' -and
        $x.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {
      $ip.Invoke(); "INVOKED '$n'"; exit 0             # page buttons (Chromium accessibility)
    }
    if ($n -eq $Button) {
      # Electron's message box is a TaskDialog whose custom buttons have IDs 100 + index; TDM_CLICK_BUTTON presses one.
      $sig = '[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);'
      $u = Add-Type -MemberDefinition $sig -Name U -Namespace W -PassThru
      [void]$u::PostMessage([IntPtr]$Hwnd, 0x0466, [IntPtr](100 + $idx), [IntPtr]::Zero)   # TDM_CLICK_BUTTON
      "PRESSED '$n' (button id $(100 + $idx))"; exit 0
    }
    $idx++
  }
}
exit 3
