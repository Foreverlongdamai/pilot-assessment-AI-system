using System.Diagnostics;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using PilotAssessment.Desktop.Services.Backend;
using Windows.Storage.Pickers;

namespace PilotAssessment.Desktop.Views;

public sealed partial class SceneAssessmentWindow
{
    private bool _showBriefing = true;
    private string? _briefingDirectory;

    private void OnBriefingNavigation(object sender, RoutedEventArgs args)
    {
        if (_busy || _dialogOpen) { return; }
        _showBriefing = true;
        UpdateViewVisibility();
    }

    private void OnBriefingHistoryClick(object sender, RoutedEventArgs args) =>
        BriefingSession.Visibility = BriefingHistory.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;

    private async void OnChooseBriefingCsv(object sender, RoutedEventArgs args)
    {
        if (_busy || _dialogOpen) { return; }
        _dialogOpen = true;
        UpdateActions();
        try
        {
            var picker = new FileOpenPicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary };
            picker.FileTypeFilter.Add(".csv");
            WinRT.Interop.InitializeWithWindow.Initialize(picker, App.WindowHandle);
            if (await picker.PickSingleFileAsync() is { } file)
            {
                BriefingCsv.Text = file.Path;
            }
        }
        catch (Exception error) { ShowBriefingError(error); }
        finally
        {
            _dialogOpen = false;
            UpdateActions();
        }
    }

    private async void OnRunBriefing(object sender, RoutedEventArgs args)
    {
        if (_busy || _dialogOpen) { return; }
        _busy = true;
        UpdateActions();
        BriefingStatus.IsOpen = false;
        BriefingResults.Visibility = Visibility.Collapsed;
        _briefingDirectory = null;
        BriefingProgress.Visibility = Visibility.Visible;
        try
        {
            var csv = BriefingCsv.Text.Trim();
            var scene = (string)((ComboBoxItem)BriefingScene.SelectedItem).Tag;
            var pilot = BriefingPilot.Text.Trim();
            var session = BriefingHistory.IsChecked == true ? BriefingSession.Text.Trim() : null;
            var result = await FlightBriefingRunner.RunAsync(csv, scene, pilot, session);
            _briefingDirectory = result.DirectoryPath;
            BriefingResultHeading.Text = $"本次场景评估 · {BriefingStatusLabel(result.Status)}";
            BriefingResultRecord.Text = $"{scene}　{Path.GetFileName(csv)}　{pilot}";
            BriefingSubjectList.Children.Clear();
            foreach (var subject in result.Subjects)
            {
                var score = subject.Score is { } value ? $"参考分 {value:0.0}" : "无参考分";
                BriefingSubjectList.Children.Add(Text($"{subject.Name}　{BriefingStatusLabel(subject.Status)}　{score}"));
            }
            BriefingResults.Visibility = Visibility.Visible;
        }
        catch (Exception error) { ShowBriefingError(error); }
        finally
        {
            BriefingProgress.Visibility = Visibility.Collapsed;
            _busy = false;
            UpdateActions();
        }
    }

    private static string BriefingStatusLabel(string status) => status switch
    {
        "pass" => "通过",
        "fail" => "未通过",
        "incomplete" => "记录不完整",
        _ => status,
    };

    private void OnOpenBriefing(object sender, RoutedEventArgs args) => OpenBriefingResult(true);
    private void OnOpenBriefingDirectory(object sender, RoutedEventArgs args) => OpenBriefingResult(false);

    private void OpenBriefingResult(bool report)
    {
        if (_briefingDirectory is null) { return; }
        var path = report ? Path.Combine(_briefingDirectory, "report.html") : _briefingDirectory;
        try
        {
            using var process = Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
        }
        catch (Exception error) { ShowBriefingError(error); }
    }

    private void ShowBriefingError(Exception error)
    {
        BriefingStatus.Severity = InfoBarSeverity.Error;
        BriefingStatus.Title = "操作未完成";
        BriefingStatus.Message = error.Message;
        BriefingStatus.IsOpen = true;
    }
}
