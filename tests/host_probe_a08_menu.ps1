param([Parameter(Mandatory)][int]$GameProcess, [Parameter(Mandatory)][string]$Item)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$desktop = [Windows.Automation.AutomationElement]::RootElement
$scope = [Windows.Automation.TreeScope]
$element = [Windows.Automation.AutomationElement]
$owned = [Windows.Automation.PropertyCondition]::new($element::ProcessIdProperty, $GameProcess)
$menuType = [Windows.Automation.PropertyCondition]::new($element::ControlTypeProperty,[Windows.Automation.ControlType]::MenuItem)
function Find-MenuItem([string]$Label) {
    foreach ($window in $desktop.FindAll($scope::Children,$owned)) {
        foreach ($entry in $window.FindAll($scope::Descendants,$menuType)) {
            if ($entry.Current.ProcessId -eq $GameProcess -and ($entry.Current.Name -replace '\(&?[A-Z]\)$','' -replace '&','') -eq $Label) { return $entry }
        }
    }
}
$labels = @{
    title='タイトル画面へ戻る'; reload_all='全コードを読み直す'; reload_folder='フォルダを読み直す'
    reload_files='ファイルを読み直す'; debug_config='コンフィグ'; reboot='再起動'; exit='終了'
    log='ログを保存する...'; clipboard='ログをクリップボードにコピー'
}
$parent = if ($Item -eq 'debug_config') {'設定'} else {'ファイル'}
$menu = Find-MenuItem $parent
if (!$menu) {
    $names = foreach ($window in $desktop.FindAll($scope::Children,$owned)) {
        foreach ($e in $window.FindAll($scope::Descendants,[Windows.Automation.Condition]::TrueCondition)) {
            "$($e.Current.ControlType.ProgrammaticName):$($e.Current.Name)"
        }
    }
    throw "Menu missing: $parent. Found $($names -join ', ')"
}
$menu.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
$leaf = Find-MenuItem $labels[$Item]
if (!$leaf) {
    $names = foreach ($window in $desktop.FindAll($scope::Children,$owned)) {
        foreach ($e in $window.FindAll($scope::Descendants,$menuType)) {$e.Current.Name}
    }
    throw "Menu missing: $Item; accessible names: $($names -join ', ')"
}
$leaf.GetCurrentPattern([Windows.Automation.InvokePattern]::Pattern).Invoke()
