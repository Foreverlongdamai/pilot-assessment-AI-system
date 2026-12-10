using PilotAssessment.Desktop.Core.Protocol;
using PilotAssessment.Desktop.Core.SceneAssessment;

namespace PilotAssessment.Desktop.Services.Backend;

public sealed class SceneBackendConnection : IAsyncDisposable
{
    private SidecarProcessHost? _host;

    public SceneGateway? Gateway { get; private set; }

    public async Task ConnectAsync(CancellationToken cancellationToken = default)
    {
        if (_host is not null)
        {
            await _host.DisposeAsync();
            _host = null;
            Gateway = null;
        }

        var located = BackendRuntimeLocator.Locate(pythonModule: "pilot_assessment.scene_assessment");
        var options = new BackendLaunchOptions(
            located.ExecutablePath,
            located.Arguments,
            located.WorkingDirectory,
            located.EnvironmentVariables,
            located.StartupTimeout,
            located.ShutdownTimeout,
            64 * 1024 * 1024);
        _host = await SidecarProcessHost.StartAsync(options, cancellationToken,
            ["runtime.protocol.v1", "scene.assessment.v1"]);
        Gateway = new SceneGateway(_host.Client);
    }

    public async ValueTask DisposeAsync()
    {
        var host = _host;
        _host = null;
        Gateway = null;
        if (host is not null)
        {
            await host.DisposeAsync();
        }
    }
}
