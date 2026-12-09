using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Rendering;

[Serializable] internal class BridgeReply { public string error; public string summary; }
[Serializable] internal class PointData
{
    public float x, y, z;
    internal Vector3 Vector => new Vector3(x, y, z);
}
[Serializable] internal class NodeData : PointData { public string id; public bool source, sink; }
[Serializable] internal class PipeData
{
    public string id, from_node, to_node;
    public float diameter_m, length_m, roughness_n, slope, qmax;
    public PointData[] points;
}
[Serializable] internal class ScenarioData { public string id, condition; public float intensity_mm_h; }
[Serializable] internal class LegendData { public string range, label, color; }
[Serializable] internal class NetworkData : BridgeReply
{
    public int schema;
    public bool provisional;
    public string warnings;
    public NodeData[] nodes;
    public PipeData[] pipes;
    public ScenarioData[] scenarios;
    public LegendData[] legend;
}
[Serializable] internal class PipeFrame
{
    public string id;
    public float utilization, offered_m3_s, transported_m3_s, transported_utilization;
    public float depth_fraction, spill_strength;
}
[Serializable] internal class NodeFrame { public string id; public float depth_fraction, spill_strength; }
[Serializable] internal class FrameData { public float time_min; public PipeFrame[] pipes; public NodeFrame[] nodes; }
[Serializable] internal class DischargePeakData { public string scenario_id; public float time_min, flow_m3_s; }
[Serializable] internal class RunData : BridgeReply
{
    public ScenarioData scenario;
    public FrameData[] frames;
    public DischargePeakData discharge_peak;
}
[Serializable] internal class ComparisonRow { public string pipe_id; public float a_pct, b_pct; }
[Serializable] internal class ComparisonData : BridgeReply { public ComparisonRow[] rows; }
[Serializable] internal class MaxFlowRow { public string id; public float flow_m3_s; public bool in_cut; }
[Serializable] internal class MaxFlowData : BridgeReply { public float total_m3_s; public MaxFlowRow[] rows; }
[Serializable] internal class FlowInterventionData : BridgeReply { public float total_m3_s; public string[] cut_ids; }
[Serializable] internal class ViewerSession
{
    public NetworkData network;
    public RunData run;
    public bool has_run;
    public string dataset, duration, interval, selected, color_mode;
    public int step;
}

internal sealed class BicentenarioViewer : MonoBehaviour
{
    private enum Panel { Simulation, Data, Comparison, MaxFlow }

    private string root, dataset, loadedDataset, reportFolder;
    private string duration = "60", interval = "1", runDuration, runInterval, query = "";
    private string comparisonA, comparisonB, comparisonDuration, comparisonInterval;
    private string status = "", selected;
    private NetworkData data;
    private NetworkScene model;
    private RunData run;
    private ComparisonData comparison;
    private MaxFlowData maxFlow;
    private FlowInterventionData intervention;
    private string interventionPipe = "", interventionCapacity = "", interventionLabel;
    private bool showCut = true;
    private bool showAllFlows;
    private GUIStyle headingStyle, valueStyle;
    private Dictionary<string, PipeData> pipes;
    private Color[] palette;
    private Dictionary<string, float> peaks = new Dictionary<string, float>();
    private Camera viewerCamera;
    private Panel panel;
    private Vector2 scroll;
    private Vector3 focus;
    private float yaw = 26, pitch = 51, zoom = 91, lastTick;
    private int step, scenario = 1, other = 4;
    private bool moving, busy, surface, minimap = true;
    private string sessionFile;
    private DateTime sessionModified;
    private float nextSessionCheck;
    private bool transportedColors;
    private float SidebarWidth => Mathf.Min(374, Screen.width * .43f);

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    private static void Boot()
    {
        if (!FindFirstObjectByType<BicentenarioViewer>())
            new GameObject("Bicentenario · Visor 3D").AddComponent<BicentenarioViewer>();
    }

    private async void Start()
    {
        RenderSettings.ambientMode = AmbientMode.Flat;
        RenderSettings.ambientLight = new Color(.46f, .52f, .56f);
        QualitySettings.antiAliasing = 4;
        viewerCamera = new GameObject("Cámara de maqueta").AddComponent<Camera>();
        viewerCamera.clearFlags = CameraClearFlags.SolidColor;
        viewerCamera.backgroundColor = new Color(.075f, .12f, .15f);
        viewerCamera.farClipPlane = 320;
        viewerCamera.allowMSAA = true;
        var sun = new GameObject("Luz de estudio").AddComponent<Light>();
        sun.type = LightType.Directional;
        sun.intensity = 1.22f;
        sun.shadows = LightShadows.Soft;
        sun.shadowStrength = .64f;
        sun.transform.rotation = Quaternion.Euler(43, -41, 0);
        root = Environment.GetEnvironmentVariable("BICENTENARIO_ROOT");
        if (string.IsNullOrWhiteSpace(root))
            root = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "..", ".."));
        dataset = Path.Combine(root, "data", "DataSetBicentenario.xlsx");
        reportFolder = string.IsNullOrEmpty(Environment.GetEnvironmentVariable("BICENTENARIO_BRIDGE"))
            ? Path.Combine(root, "visualizacion_3d", "reportes")
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
                           "Ciudad Bicentenario", "Reportes");
        sessionFile = Environment.GetEnvironmentVariable("BICENTENARIO_SESSION");
        if (string.IsNullOrEmpty(sessionFile)) await Load();
        else
        {
            Application.runInBackground = true;
            RefreshSession();
        }
    }

    private void RefreshSession()
    {
        try
        {
            DateTime modified = File.GetLastWriteTimeUtc(sessionFile);
            if (modified == sessionModified || !File.Exists(sessionFile)) return;
            ViewerSession session = JsonUtility.FromJson<ViewerSession>(File.ReadAllText(sessionFile));
            if (session == null || session.network == null ||
                (session.has_run && (session.run == null || session.run.frames == null || session.run.frames.Length == 0)))
                throw new InvalidDataException("La sesión de escritorio está incompleta.");
            SetNetwork(session.network, session.dataset);
            dataset = session.dataset;
            transportedColors = session.color_mode == "transported";
            if (session.has_run)
            {
                run = session.run;
                duration = runDuration = session.duration;
                interval = runInterval = session.interval;
                int choice = Array.FindIndex(data.scenarios, item => item.id == run.scenario.id);
                if (choice >= 0) scenario = choice;
                SetStep(session.step);
            }
            if (!string.IsNullOrEmpty(session.selected) && pipes.ContainsKey(session.selected))
                SelectPipe(session.selected, false);
            status = "Sesión de escritorio sincronizada";
            UnityEngine.Debug.Log($"Sesión de escritorio sincronizada. Tuberías: {data.pipes.Length}. Paso: {step}.");
            sessionModified = modified;
        }
        catch (Exception error)
        {
            if (status != error.Message) UnityEngine.Debug.LogWarning(error.ToString());
            status = error.Message;
        }
    }

    private void Update()
    {
        if (!viewerCamera) return;
        float unscaled = Time.unscaledTime;
        if (!string.IsNullOrEmpty(sessionFile) && !busy && unscaled >= nextSessionCheck)
        {
            nextSessionCheck = unscaled + .5f;
            RefreshSession();
        }
        if (moving && run != null && unscaled - lastTick >= .22f)
        {
            lastTick = unscaled;
            SetStep(step + 1);
            if (step == run.frames.Length - 1) SetMoving(false);
        }

        float side = SidebarWidth;
        viewerCamera.rect = new Rect(0, 0, 1 - side / Screen.width, 1);
        if (Input.mousePosition.x < Screen.width - side && Input.mousePosition.y < Screen.height - 58)
        {
            if (Input.GetMouseButton(1))
            {
                yaw += Input.GetAxis("Mouse X") * 4;
                pitch = Mathf.Clamp(pitch - Input.GetAxis("Mouse Y") * 4, 12, 85);
            }
            if (Input.GetMouseButton(2))
            {
                Vector3 right = viewerCamera.transform.right;
                Vector3 forward = Vector3.Cross(right, Vector3.up);
                focus -= (right * Input.GetAxis("Mouse X") + forward * Input.GetAxis("Mouse Y")) * zoom * .010f;
            }
            zoom = Mathf.Clamp(zoom - Input.mouseScrollDelta.y * zoom * .10f, 5, 158);
            if (Input.GetMouseButtonDown(0) && (!minimap || Input.mousePosition.y > 145 || Input.mousePosition.x > 213))
            {
                Ray ray = viewerCamera.ScreenPointToRay(Input.mousePosition);
                if (Physics.Raycast(ray, out RaycastHit hit))
                {
                    var marker = hit.collider.GetComponentInParent<PipeHit>();
                    if (marker) SelectPipe(marker.id, false);
                }
            }
        }
        viewerCamera.transform.rotation = Quaternion.Euler(pitch, yaw, 0);
        viewerCamera.transform.position = focus - viewerCamera.transform.forward * zoom;
    }

    private void OnDestroy() { model?.Dispose(); }

    private async Task Load()
    {
        if (busy) return;
        string path = dataset.Trim().Trim('"');
        await Perform(async () =>
        {
            NetworkData result = await Call<NetworkData>("load", "--dataset", path);
            SetNetwork(result, path);
        });
    }

    private void SetNetwork(NetworkData result, string path)
    {
        if (result.schema != 1 || result.scenarios.Length == 0)
            throw new InvalidDataException("El puente devolvió una red incompatible.");
        var next = new NetworkScene(result);
        model?.Dispose();
        model = next;
        data = result;
        pipes = result.pipes.ToDictionary(pipe => pipe.id);
        palette = data.legend.Select(entry =>
        {
            ColorUtility.TryParseHtmlString(entry.color, out Color tint);
            return tint;
        }).ToArray();
        scenario = Mathf.Clamp(1, 0, data.scenarios.Length - 1);
        other = data.scenarios.Length - 1;
        loadedDataset = path;
        run = null;
        comparison = null;
        maxFlow = null;
        intervention = null;
        interventionPipe = interventionCapacity = "";
        selected = null;
        surface = false;
        step = 0;
        moving = transportedColors = false;
        peaks.Clear();
        Fit();
        status = $"{data.pipes.Length} tuberías · {data.nodes.Length} pozos";
    }

    private async Task StartRun()
    {
        string scenarioId = data.scenarios[scenario].id;
        string minutes = duration, delta = interval;
        await Perform(async () =>
        {
            RunData result = await Call<RunData>("run", "--dataset", loadedDataset,
                "--scenario", scenarioId, "--duration", minutes, "--interval", delta);
            if (result.frames.Length == 0) throw new InvalidDataException("La simulación no devolvió estados.");
            run = result;
            runDuration = minutes;
            runInterval = delta;
            SetStep(0);
            SetMoving(result.frames.Length > 1);
            status = $"Escenario {result.scenario.id} · {result.scenario.intensity_mm_h:g} mm/h";
        });
    }

    private async Task Compare()
    {
        string a = data.scenarios[scenario].id, b = data.scenarios[other].id;
        string minutes = duration, delta = interval;
        await Perform(async () =>
        {
            comparison = await Call<ComparisonData>("compare", "--dataset", loadedDataset,
                "--scenario", a, "--other", b, "--duration", minutes, "--interval", delta);
            comparisonA = a;
            comparisonB = b;
            comparisonDuration = minutes;
            comparisonInterval = delta;
            status = "Comparación calculada por Python.";
        });
    }

    private async Task Export()
    {
        await Perform(async () =>
        {
            var args = new List<string> { "report", "--dataset", loadedDataset,
                "--scenario", run.scenario.id, "--duration", runDuration, "--interval", runInterval,
                "--output-folder", reportFolder };
            if (comparison != null && comparisonDuration == runDuration && comparisonInterval == runInterval)
                args.AddRange(new[] { "--compare-a", comparisonA, "--compare-b", comparisonB });
            var reply = await Call<BridgeReply>(args.ToArray());
            status = reply.summary;
        });
    }

    private async Task CalculateMaxFlow()
    {
        await Perform(async () =>
        {
            maxFlow = await Call<MaxFlowData>("max-flow", "--dataset", loadedDataset);
            if (string.IsNullOrEmpty(interventionPipe))
                interventionPipe = maxFlow.rows.FirstOrDefault(row => row.in_cut)?.id ?? "";
            UpdateCutOverlay();
            status = "Flujo máximo calculado.";
        }, pausePlayback: false);
    }

    private async Task CalculateIntervention()
    {
        string pipe = interventionPipe.Trim(), capacity = interventionCapacity.Trim();
        await Perform(async () =>
        {
            intervention = await Call<FlowInterventionData>("max-flow-intervention",
                "--dataset", loadedDataset, "--pipe", pipe, "--capacity", capacity);
            interventionLabel = $"{pipe.ToUpperInvariant()} · {capacity} m³/s";
            status = "Intervención calculada.";
        }, pausePlayback: false);
    }

    private async Task Perform(Func<Task> operation, bool pausePlayback = true)
    {
        if (busy) return;
        if (pausePlayback) SetMoving(false);
        busy = true;
        status = "Consultando el motor Python…";
        try { await operation(); }
        catch (Exception error) { status = error.Message; }
        finally { busy = false; }
    }

    private async Task<T> Call<T>(params string[] args) where T : BridgeReply
    {
        string bundledBridge = Environment.GetEnvironmentVariable("BICENTENARIO_BRIDGE");
        var payload = await Task.Run(() => RunBridge(bundledBridge, args));
        if (payload.Item1.Length == 0)
            throw new InvalidOperationException(string.IsNullOrEmpty(payload.Item2)
                ? "El backend terminó sin devolver resultados." : payload.Item2);
        T value = JsonUtility.FromJson<T>(payload.Item1);
        if (value == null) throw new InvalidDataException("El backend devolvió datos sin formato JSON.");
        if (!string.IsNullOrEmpty(value.error)) throw new InvalidOperationException(value.error);
        return value;
    }

    private (string, string) RunBridge(string bundledBridge, string[] args)
    {
        bool packaged = !string.IsNullOrEmpty(bundledBridge);
        string python = Environment.GetEnvironmentVariable("BICENTENARIO_PYTHON");
        if (!packaged && string.IsNullOrWhiteSpace(python))
        {
            string local = Path.Combine(root, ".venv", "Scripts", "python.exe");
            python = File.Exists(local) ? local : "python";
        }
        string script = Path.Combine(root, "visualizacion_3d", "puente.py");
        if (!packaged && !File.Exists(script))
            throw new FileNotFoundException("No se encontró el puente Python.", script);
        string resultFile = packaged ? Path.GetTempFileName() : null;
        try
        {
            string arguments = (packaged ? "--bridge " : "-B " + Quote(script) + " ")
                + string.Join(" ", args.Select(Quote));
            if (packaged) arguments += " --output-json " + Quote(resultFile);
            var info = new ProcessStartInfo
            {
                FileName = packaged ? bundledBridge : python, Arguments = arguments, WorkingDirectory = root,
                UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true,
                CreateNoWindow = true, StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            using (var process = Process.Start(info))
            {
                Task<string> output = process.StandardOutput.ReadToEndAsync();
                Task<string> errors = process.StandardError.ReadToEndAsync();
                if (!process.WaitForExit(120000))
                {
                    process.Kill();
                    throw new TimeoutException("El backend tardó más de dos minutos.");
                }
                string stdout = output.GetAwaiter().GetResult();
                string stderr = errors.GetAwaiter().GetResult();
                return ((packaged ? File.ReadAllText(resultFile) : stdout).Trim(), stderr.Trim());
            }
        }
        finally
        {
            if (resultFile != null) File.Delete(resultFile);
        }
    }

    private static string Quote(string text)
    {
        // Las barras seguidas de comillas y las barras finales requieren escape en Windows.
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in text)
        {
            if (c == '\\') { ++slashes; continue; }
            result.Append('\\', c == '"' ? slashes * 2 + 1 : slashes);
            result.Append(c);
            slashes = 0;
        }
        result.Append('\\', slashes * 2);
        return result.Append('"').ToString();
    }

    private void Fit() { focus = Vector3.zero; yaw = 26; pitch = 51; zoom = 91; }

    private void SelectPipe(string id, bool center)
    {
        if (pipes == null) return;
        id = id.Trim().ToUpperInvariant();
        if (!pipes.ContainsKey(id) && int.TryParse(id, out int number)) id = "P" + number;
        if (!pipes.ContainsKey(id)) { status = $"No se encontró la tubería {id}."; return; }
        selected = id;
        if (panel != Panel.MaxFlow) panel = Panel.Simulation;
        if (center) { focus = model.Pipes[id].center; zoom = Mathf.Min(zoom, 29); }
        DrawFrame();
    }

    private void SetMoving(bool active)
    {
        moving = active;
        lastTick = Time.unscaledTime;
        DrawFrame();
    }

    private void SetStep(int next)
    {
        if (run == null) return;
        next = Mathf.Clamp(next, 0, run.frames.Length - 1);
        int from = step + 1;
        if (next <= step || peaks.Count == 0)
        {
            from = 0;
            peaks.Clear();
        }
        for (int i = from; i <= next; ++i)
            foreach (PipeFrame pipe in run.frames[i].pipes)
            {
                peaks.TryGetValue(pipe.id, out float peak);
                peaks[pipe.id] = Mathf.Max(peak, pipe.utilization);
            }
        step = next;
        DrawFrame();
    }

    private void DrawFrame()
    {
        if (model == null) return;
        FrameData frame = run == null ? null : run.frames[step];
        model.Apply(frame, palette, selected, moving, transportedColors);
        model.Weather(run == null || step == 0 ? 0 : run.scenario.intensity_mm_h, moving);
    }

    private void OnGUI()
    {
        headingStyle ??= new GUIStyle(GUI.skin.label) { fontSize = 17, fontStyle = FontStyle.Bold };
        valueStyle ??= new GUIStyle(GUI.skin.label) { fontSize = 26, fontStyle = FontStyle.Bold };
        float side = SidebarWidth;
        float left = Screen.width - side;
        float headerWidth = Mathf.Min(430, left - 24);
        FillRect(new Rect(12, 12, headerWidth, 48), new Color(.055f, .095f, .13f, .96f));
        FillRect(new Rect(12, 12, 3, 48), new Color(.32f, .78f, .82f));
        GUI.Label(new Rect(23, 17, headerWidth - 16, 25), "Ciudad Bicentenario", headingStyle);
        GUI.Label(new Rect(24, 38, headerWidth - 17, 20),
            selected == null ? "Red de alcantarillado" : "Tubería seleccionada · " + selected);
        FillRect(new Rect(left, 0, side, Screen.height), new Color(.10f, .14f, .18f));
        FillRect(new Rect(left, 0, 1, Screen.height), new Color(.28f, .36f, .43f));
        GUILayout.BeginArea(new Rect(left+10, 10, side-20, Screen.height-20));
        GUILayout.BeginHorizontal();
        Tab("Simulación", Panel.Simulation);
        Tab("Datos", Panel.Data);
        Tab("Comparar", Panel.Comparison);
        Tab("Flujo máx.", Panel.MaxFlow);
        GUILayout.EndHorizontal();
        scroll = GUILayout.BeginScrollView(scroll);
        GUILayout.Label(status);
        if (data == null || panel == Panel.Data) DrawData();
        else if (panel == Panel.Comparison) DrawComparison();
        else if (panel == Panel.MaxFlow) DrawMaxFlow();
        else DrawSimulation();
        GUILayout.EndScrollView();
        GUILayout.EndArea();
        if (minimap && data != null) DrawMinimap(new Rect(12, Screen.height - 139, 195, 124));
    }

    private void Tab(string label, Panel target)
    {
        Color previous = GUI.backgroundColor;
        if (panel == target) GUI.backgroundColor = new Color(.47f, .83f, .91f);
        bool clicked = GUILayout.Button(label);
        GUI.backgroundColor = previous;
        if (clicked && panel != target)
        {
            panel = target;
            scroll = Vector2.zero;
            UpdateCutOverlay();
        }
    }

    private static void FillRect(Rect rect, Color tint)
    {
        Color previous = GUI.color;
        GUI.color = tint;
        GUI.DrawTexture(rect, Texture2D.whiteTexture);
        GUI.color = previous;
    }

    private void UpdateCutOverlay()
    {
        if (maxFlow == null || model == null) return;
        model.ShowMinCut(maxFlow.rows.Where(row => row.in_cut).Select(row => pipes[row.id]),
                         panel == Panel.MaxFlow && showCut);
    }

    private void DrawMaxFlow()
    {
        GUILayout.Label("Flujo máximo de la red", headingStyle);
        GUILayout.Label("Capacidad teórica considerando todas las fuentes.");
        GUI.enabled = !busy;
        if (GUILayout.Button("Calcular flujo máximo")) _ = CalculateMaxFlow();
        GUI.enabled = true;
        if (maxFlow == null) return;

        GUILayout.Label($"{maxFlow.total_m3_s:F5} m³/s", valueStyle);
        DischargePeakData peak = run?.discharge_peak;
        if (peak == null)
            GUILayout.Label("Ejecuta un escenario para consultar la descarga simulada.");
        else
            GUILayout.Label($"Escenario {peak.scenario_id} · pico de descarga {peak.flow_m3_s:F5} m³/s · min {peak.time_min:g}");
        GUILayout.Label("Corte mínimo");
        bool nextCut = GUILayout.Toggle(showCut, "Resaltar corte en violeta");
        if (nextCut != showCut)
        {
            showCut = nextCut;
            UpdateCutOverlay();
        }
        if (!maxFlow.rows.Any(row => row.in_cut)) GUILayout.Label("Sin tuberías en el corte.");
        foreach (MaxFlowRow row in maxFlow.rows.Where(row => row.in_cut))
            DrawMaxFlowRow(row);

        GUILayout.Space(10);
        GUILayout.Label("Probar capacidad de una tubería", headingStyle);
        GUILayout.BeginHorizontal();
        GUILayout.Label("ID");
        interventionPipe = GUILayout.TextField(interventionPipe, GUILayout.Width(55));
        GUILayout.Label("Capacidad (m³/s)");
        interventionCapacity = GUILayout.TextField(interventionCapacity);
        GUILayout.EndHorizontal();
        GUI.enabled = !busy;
        if (GUILayout.Button("Probar intervención")) _ = CalculateIntervention();
        GUI.enabled = true;
        if (intervention != null)
        {
            GUILayout.Label(interventionLabel);
            float change = intervention.total_m3_s - maxFlow.total_m3_s;
            GUILayout.Label($"Nuevo máximo {intervention.total_m3_s:F5} m³/s · cambio {change:+0.00000;-0.00000;0.00000} m³/s");
            GUILayout.Label("Corte mínimo · " + (intervention.cut_ids.Length > 0
                ? string.Join(", ", intervention.cut_ids) : "Sin tuberías en el corte"));
        }

        GUILayout.Space(10);
        showAllFlows = GUILayout.Toggle(showAllFlows, "Ver el caudal asignado a todos los tramos");
        if (showAllFlows)
            foreach (MaxFlowRow row in maxFlow.rows)
                DrawMaxFlowRow(row);
    }

    private void DrawMaxFlowRow(MaxFlowRow row)
    {
        PipeData pipe = pipes[row.id];
        if (GUILayout.Button($"{row.id}   {pipe.from_node} → {pipe.to_node}   {row.flow_m3_s:F5} / {pipe.qmax:F5} m³/s"))
            SelectPipe(row.id, true);
    }

    private void DrawData()
    {
        GUILayout.Label("Libro Excel o carpeta de CSV");
        dataset = GUILayout.TextField(dataset ?? "");
        GUILayout.BeginHorizontal();
#if UNITY_EDITOR
        if (GUILayout.Button("Abrir Excel"))
        {
            string file = UnityEditor.EditorUtility.OpenFilePanel("Abrir Excel", root, "xlsx");
            if (file.Length > 0) { dataset = file; _ = Load(); }
        }
        if (GUILayout.Button("Abrir carpeta CSV"))
        {
            string folder = UnityEditor.EditorUtility.OpenFolderPanel("Abrir carpeta CSV", root, "");
            if (folder.Length > 0) { dataset = folder; _ = Load(); }
        }
#endif
        if (GUILayout.Button("Cargar ruta")) _ = Load();
        GUILayout.EndHorizontal();
        if (data == null) return;
        GUILayout.Space(8);
        GUILayout.Label("Avisos de la carga");
        GUILayout.TextArea(string.IsNullOrWhiteSpace(data.warnings) ? "Sin avisos." : data.warnings);
        GUILayout.Label("Carpeta para exportar");
        reportFolder = GUILayout.TextField(reportFolder);
        GUI.enabled = run != null && !busy;
        if (GUILayout.Button("Exportar reporte TXT y CSV")) _ = Export();
        GUI.enabled = true;
    }

    private void DrawSimulation()
    {
        GUILayout.Label(data.provisional ? "Llenado y rebose provisionales" : "Estados hidráulicos");
        DrawScenario(ref scenario, "Lluvia");
        GUILayout.BeginHorizontal();
        GUILayout.Label("Duración (min)");
        duration = GUILayout.TextField(duration, GUILayout.Width(53));
        GUILayout.Label("Paso");
        interval = GUILayout.TextField(interval, GUILayout.Width(48));
        GUILayout.EndHorizontal();
        GUI.enabled = !busy;
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Iniciar")) _ = StartRun();
        GUI.enabled = !busy && run != null;
        if (GUILayout.Button(moving ? "Pausar" : "Reanudar"))
        {
            if (!moving && step == run.frames.Length - 1) SetStep(0);
            SetMoving(!moving);
        }
        if (GUILayout.Button("Reiniciar")) { SetMoving(false); SetStep(0); }
        GUILayout.EndHorizontal();
        GUI.enabled = true;
        if (run != null)
        {
            GUILayout.Label($"Minuto {run.frames[step].time_min:g} / {run.frames[run.frames.Length-1].time_min:g} · {run.scenario.intensity_mm_h:g} mm/h");
            int target = Mathf.RoundToInt(GUILayout.HorizontalSlider(step, 0, Mathf.Max(1, run.frames.Length - 1)));
            if (step != target) { SetMoving(false); SetStep(target); }
        }

        GUILayout.Space(9);
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("Ajustar vista")) Fit();
        bool nextSurface = GUILayout.Toggle(surface, "Superficie");
        minimap = GUILayout.Toggle(minimap, "Minimapa");
        GUILayout.EndHorizontal();
        if (surface != nextSurface) { surface = nextSurface; model.ShowSurface(surface); }
        GUILayout.Label("Botón derecho: órbita · central: desplazar · rueda: zoom");
        GUILayout.BeginHorizontal();
        query = GUILayout.TextField(query);
        if (GUILayout.Button("Buscar tubería")) SelectPipe(query, true);
        GUILayout.EndHorizontal();
        DrawDetails();
        GUILayout.Space(7);
        foreach (LegendData legend in data.legend)
        {
            Color old = GUI.contentColor;
            ColorUtility.TryParseHtmlString(legend.color, out Color tint);
            GUI.contentColor = tint;
            GUILayout.Label($"{legend.range}   {legend.label}");
            GUI.contentColor = old;
        }

        if (run == null) return;
        GUILayout.Space(8);
        FrameData frame = run.frames[step];
        GUILayout.Label($"Resumen · {frame.pipes.Count(p => p.utilization > 100)} sobrecargadas en este instante");
        GUILayout.Label($"Pozos con rebose visual · {frame.nodes.Count(n => n.spill_strength > 0)}");
        GUILayout.Label($"Tramos con rebose visual · {frame.pipes.Count(p => p.spill_strength > 0)}");
        GUILayout.Label("Tuberías críticas · máximo hasta este instante");
        foreach (var peak in peaks.Where(p => p.Value > 0).OrderByDescending(p => p.Value))
            if (GUILayout.Button($"{peak.Key}   {peak.Value:F1} %")) SelectPipe(peak.Key, true);
    }

    private void DrawDetails()
    {
        if (selected == null) return;
        PipeData pipe = pipes[selected];
        GUILayout.Label($"{pipe.id} · {pipe.from_node} → {pipe.to_node}");
        GUILayout.Label($"L {pipe.length_m:g} m   Ø {pipe.diameter_m:g} m   n {pipe.roughness_n:g}");
        GUILayout.Label($"Pendiente {pipe.slope:g} m/m   Qmáx {pipe.qmax:g} m³/s");
        if (run != null)
        {
            PipeFrame state = run.frames[step].pipes.First(p => p.id == selected);
            GUILayout.Label($"Demanda {state.offered_m3_s:F3} m³/s · {state.utilization:F2} %");
            GUILayout.Label($"Transportado {state.transported_m3_s:F3} m³/s · {state.transported_utilization:F2} %");
            GUILayout.Label($"Altura visual {state.depth_fraction * 100:F0} % del diámetro");
            if (state.spill_strength > 0)
                GUILayout.Label(data.provisional ? "Rebose simulado por capacidad excedida" : "Rebose en la entrada del tramo");
        }
    }

    private void DrawComparison()
    {
        DrawScenario(ref scenario, "Escenario A");
        DrawScenario(ref other, "Escenario B");
        GUILayout.Label($"Duración {duration} min · paso {interval} min");
        GUI.enabled = !busy && scenario != other;
        if (GUILayout.Button("Comparar utilización máxima")) _ = Compare();
        GUI.enabled = true;
        if (comparison == null) return;
        GUILayout.Label(comparison.summary);
        foreach (ComparisonRow row in comparison.rows)
            if (GUILayout.Button($"{row.pipe_id}    {row.a_pct:F1} % → {row.b_pct:F1} %"))
                SelectPipe(row.pipe_id, true);
    }

    private void DrawScenario(ref int index, string label)
    {
        ScenarioData item = data.scenarios[index];
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("‹", GUILayout.Width(26)))
            index = (index + data.scenarios.Length - 1) % data.scenarios.Length;
        GUILayout.Label($"{label} · {item.id} · {item.intensity_mm_h:g} mm/h · {item.condition}");
        if (GUILayout.Button("›", GUILayout.Width(26))) index = (index + 1) % data.scenarios.Length;
        GUILayout.EndHorizontal();
    }

    private void DrawMinimap(Rect box)
    {
        GUI.Box(box, "Vista general");
        Rect map = new Rect(box.x+8, box.y+22, box.width-16, box.height-30);
        Vector2 Project(PointData p) => new Vector2(
            map.x + (p.x / 96f + .5f) * map.width, map.y + (.5f - p.z / 60f) * map.height);
        if (Event.current.type == EventType.Repaint)
        {
            foreach (PipeData pipe in data.pipes)
                for (int i = 1; i < pipe.points.Length; ++i)
                {
                    Vector2 a = Project(pipe.points[i-1]), b = Project(pipe.points[i]);
                    Matrix4x4 previous = GUI.matrix;
                    Color tint = GUI.color;
                    GUI.color = pipe.id == selected ? Color.yellow : new Color(.46f, .73f, .79f);
                    GUIUtility.RotateAroundPivot(Mathf.Atan2(b.y-a.y, b.x-a.x) * Mathf.Rad2Deg, a);
                    GUI.DrawTexture(new Rect(a.x, a.y, Vector2.Distance(a, b), 1.3f), Texture2D.whiteTexture);
                    GUI.matrix = previous;
                    GUI.color = tint;
                }
        }
        if (Event.current.type == EventType.MouseDown && map.Contains(Event.current.mousePosition))
        {
            Vector2 p = Event.current.mousePosition;
            focus = new Vector3(((p.x-map.x)/map.width-.5f)*96, 0, (.5f-(p.y-map.y)/map.height)*60);
            Event.current.Use();
        }
    }
}
