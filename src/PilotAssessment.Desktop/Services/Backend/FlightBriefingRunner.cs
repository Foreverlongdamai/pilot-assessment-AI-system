using System.Diagnostics;
using System.Text.Json;

using PilotAssessment.Desktop.Core.Protocol;

namespace PilotAssessment.Desktop.Services.Backend;

internal sealed record BriefingSubject(string Name, string Status, double? Score);

internal sealed record FlightBriefingResult(string DirectoryPath, string Status, List<BriefingSubject> Subjects);

internal static class FlightBriefingRunner
{
    public static async Task<FlightBriefingResult> RunAsync(
        string csv, string scene, string pilot, string? sessionId)
    {
        if (!File.Exists(csv))
        {
            throw new FileNotFoundException("找不到所选 CSV，请重新选择文件。", csv);
        }
        var local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "PilotAssessment", "Briefings");
        var directory = Path.Combine(local, scene, $"{DateTime.Now:yyyyMMdd-HHmmss}-{Guid.NewGuid():N}");
        var options = BackendRuntimeLocator.Locate(pythonModule: "pilot_assessment.scene_assessment.briefing_cli");
        var start = SidecarProcessHost.CreateStartInfo(options);
        foreach (var arg in new[] { Path.GetFullPath(csv), "--scene", scene, "--output-dir", directory })
        {
            start.ArgumentList.Add(arg);
        }
        if (pilot.Length > 0)
        {
            start.ArgumentList.Add("--pilot");
            start.ArgumentList.Add(pilot);
        }
        if (sessionId is not null)
        {
            if (sessionId.Length == 0 || pilot.Length == 0)
            {
                throw new ArgumentException("保存训练档案需要飞行员标识和训练批次。");
            }
            start.ArgumentList.Add("--session-id");
            start.ArgumentList.Add(sessionId);
            start.ArgumentList.Add("--history");
            start.ArgumentList.Add(Path.Combine(local, "history.sqlite"));
        }
        using var process = Process.Start(start) ?? throw new IOException("无法启动评估程序。");
        process.StandardInput.Close();
        var output = process.StandardOutput.ReadToEndAsync();
        var error = process.StandardError.ReadToEndAsync();
        await Task.WhenAll(output, error, process.WaitForExitAsync()).ConfigureAwait(false);
        if (process.ExitCode != 0)
        {
            var reason = (await error.ConfigureAwait(false)).Trim();
            throw new IOException(reason.Length > 0 ? reason : $"评估程序退出，错误代码 {process.ExitCode}。");
        }
        if (!File.Exists(Path.Combine(directory, "report.html")))
        {
            throw new IOException("评估程序未生成 HTML 报告。");
        }
        await using var input = File.OpenRead(Path.Combine(directory, "report.json"));
        using var document = await JsonDocument.ParseAsync(input).ConfigureAwait(false);
        var subjects = new List<BriefingSubject>();
        foreach (var subject in document.RootElement.GetProperty("subjects").EnumerateArray())
        {
            var estimate = subject.GetProperty("estimate");
            subjects.Add(new(subject.GetProperty("name").GetString()!,
                subject.GetProperty("status").GetString()!,
                estimate.ValueKind == JsonValueKind.Object ? estimate.GetProperty("score").GetDouble() : null));
        }
        return new(directory, document.RootElement.GetProperty("status").GetString()!, subjects);
    }
}
