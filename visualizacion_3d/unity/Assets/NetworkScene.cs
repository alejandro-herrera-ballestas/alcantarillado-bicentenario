using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

internal sealed class NetworkScene
{
    internal sealed class PipeVisual
    {
        internal readonly List<Mesh> water = new List<Mesh>();
        internal readonly List<GameObject> waterObjects = new List<GameObject>();
        internal readonly List<float> lengths = new List<float>();
        internal readonly List<Renderer> shell = new List<Renderer>();
        internal float radius;
        internal Vector3 center;
        internal Vector3 spillPoint;
        internal ParticleSystem spill;
        internal Transform runoff;
    }

    internal sealed class WellVisual
    {
        internal Transform water;
        internal ParticleSystem overflow;
    }

    internal readonly Dictionary<string, PipeVisual> Pipes = new Dictionary<string, PipeVisual>();
    internal readonly Dictionary<string, WellVisual> Wells = new Dictionary<string, WellVisual>();
    private readonly Material concrete, stone, iron, clay, water, runoff, drops;
    private readonly Texture2D surfaceGrain;
    private readonly MaterialPropertyBlock color = new MaterialPropertyBlock();
    private readonly List<Mesh> meshes = new List<Mesh>();
    private readonly ParticleSystem rain;
    private readonly GameObject surface;
    private GameObject cutOverlay;
    private Material cutMaterial;
    internal readonly GameObject Root;

    internal NetworkScene(NetworkData data)
    {
        Root = new GameObject("Maqueta de la red");
        concrete = Paint(new Color(.53f, .56f, .58f));
        stone = Paint(new Color(.18f, .26f, .28f));
        iron = Paint(new Color(.20f, .23f, .25f), .55f);
        clay = Paint(new Color(.60f, .31f, .16f));
        water = Paint(new Color(.06f, .65f, .82f), .25f);
        water.SetFloat("_Glossiness", .88f);
        water.SetColor("_EmissionColor", new Color(.01f, .075f, .10f));
        water.EnableKeyword("_EMISSION");
        runoff = Paint(new Color(.04f, .49f, .69f, .68f), .28f);
        runoff.SetInt("_SrcBlend", (int)BlendMode.SrcAlpha);
        runoff.SetInt("_DstBlend", (int)BlendMode.OneMinusSrcAlpha);
        runoff.SetInt("_ZWrite", 0);
        runoff.EnableKeyword("_ALPHABLEND_ON");
        runoff.renderQueue = (int)RenderQueue.Transparent;
        surfaceGrain = MakeGrain();
        concrete.mainTexture = surfaceGrain;
        clay.mainTexture = surfaceGrain;
        concrete.mainTextureScale = new Vector2(2, 1);
        clay.mainTextureScale = new Vector2(2, 1);
        drops = new Material(Shader.Find("Particles/Standard Unlit"));
        drops.SetColor("_Color", new Color(.31f, .68f, .94f));

        Cube("Base de la maqueta", new Vector3(0, -2.52f, 0), new Vector3(96, .65f, 60), stone);
        surface = Cube("Superficie", new Vector3(0, -.04f, 0), new Vector3(96, .13f, 60), concrete);
        surface.SetActive(false);
        foreach (NodeData node in data.nodes) AddWell(node);
        foreach (PipeData pipe in data.pipes) AddPipe(pipe);
        rain = Particles("Lluvia", new Vector3(0, 12, 0), false);
    }

    private static Material Paint(Color tint, float metallic = 0)
    {
        var material = new Material(Shader.Find("Standard")) { color = tint };
        material.SetFloat("_Metallic", metallic);
        material.SetFloat("_Glossiness", .38f);
        return material;
    }

    private static Texture2D MakeGrain()
    {
        const int size = 256;
        var texture = new Texture2D(size, size, TextureFormat.RGB24, true);
        var random = new System.Random(73);
        var pixels = new Color32[size * size];
        for (int y = 0; y < size; ++y)
            for (int x = 0; x < size; ++x)
            {
                float grain = .77f + Mathf.PerlinNoise(x * .065f, y * .065f) * .20f
                    + (float)random.NextDouble() * .065f;
                byte value = (byte)(Mathf.Clamp01(grain) * 255);
                pixels[y * size + x] = new Color32(value, value, value, 255);
            }
        texture.wrapMode = TextureWrapMode.Repeat;
        texture.anisoLevel = 4;
        texture.SetPixels32(pixels);
        texture.Apply(true, true);
        return texture;
    }

    internal void Dispose()
    {
        UnityEngine.Object.Destroy(Root);
        UnityEngine.Object.Destroy(surfaceGrain);
        if (cutMaterial) UnityEngine.Object.Destroy(cutMaterial);
        foreach (Mesh mesh in meshes) UnityEngine.Object.Destroy(mesh);
        foreach (Material material in new[] { concrete, stone, iron, clay, water, runoff, drops })
            UnityEngine.Object.Destroy(material);
    }

    private GameObject Part(string name, Transform parent = null)
    {
        var item = new GameObject(name);
        item.transform.SetParent(parent ? parent : Root.transform, false);
        return item;
    }

    private GameObject Cube(string name, Vector3 position, Vector3 scale, Material material)
    {
        GameObject obj = GameObject.CreatePrimitive(PrimitiveType.Cube);
        obj.name = name;
        obj.transform.SetParent(Root.transform, false);
        obj.transform.localPosition = position;
        obj.transform.localScale = scale;
        obj.GetComponent<Renderer>().sharedMaterial = material;
        obj.GetComponent<Collider>().enabled = false;
        return obj;
    }

    private Mesh NewMesh(string name)
    {
        var mesh = new Mesh { name = name };
        meshes.Add(mesh);
        return mesh;
    }

    private static Renderer AttachMesh(GameObject obj, Mesh mesh, Material material)
    {
        obj.AddComponent<MeshFilter>().sharedMesh = mesh;
        var renderer = obj.AddComponent<MeshRenderer>();
        renderer.sharedMaterial = material;
        return renderer;
    }

    private static void Quad(List<int> indices, int a, int b, int c, int d)
    {
        indices.Add(a); indices.Add(b); indices.Add(c);
        indices.Add(a); indices.Add(c); indices.Add(d);
    }

    private Mesh Shell(float outer, float inner, float length, float opening)
    {
        int count = outer >= .4f ? 64 : 48;
        var vertices = new Vector3[(count + 1) * 4];
        var uvs = new Vector2[vertices.Length];
        var triangles = new List<int>();
        for (int i = 0; i <= count; ++i)
        {
            float angle = Mathf.PI / 2 + opening / 2 + (2 * Mathf.PI - opening) * i / count;
            float x = Mathf.Cos(angle), y = Mathf.Sin(angle);
            int a = i * 4, b = a + 4;
            vertices[a] = new Vector3(x * outer, y * outer, 0);
            vertices[a+1] = new Vector3(x * outer, y * outer, length);
            vertices[a+2] = new Vector3(x * inner, y * inner, 0);
            vertices[a+3] = new Vector3(x * inner, y * inner, length);
            float u = i / (float)count;
            uvs[a] = uvs[a+2] = new Vector2(u, 0);
            uvs[a+1] = uvs[a+3] = new Vector2(u, length / 2);
            if (i == count) break;
            Quad(triangles, a, b, b+1, a+1);
            Quad(triangles, a+2, a+3, b+3, b+2);
            Quad(triangles, a, a+2, b+2, b);
            Quad(triangles, a+1, b+1, b+3, a+3);
        }
        if (opening > 0)
        {
            Quad(triangles, 0, 1, 3, 2);
            Quad(triangles, count*4, count*4+2, count*4+3, count*4+1);
        }
        var mesh = NewMesh("Pared con espesor");
        SetMesh(mesh, vertices, triangles);
        mesh.uv = uvs;
        return mesh;
    }

    private static void SetMesh(Mesh mesh, Vector3[] vertices, List<int> indices)
    {
        mesh.Clear();
        mesh.vertices = vertices;
        mesh.SetTriangles(indices, 0);
        mesh.RecalculateNormals();
        mesh.RecalculateBounds();
    }

    private void AddPipe(PipeData pipe)
    {
        var view = new PipeVisual { radius = Mathf.Max(.16f, pipe.diameter_m * .85f) };
        Pipes.Add(pipe.id, view);
        GameObject root = Part(pipe.id);
        root.AddComponent<PipeHit>().id = pipe.id;
        float f = view.radius;
        view.center = (pipe.points[0].Vector + pipe.points[pipe.points.Length-1].Vector) * .5f;
        for (int i = 1; i < pipe.points.Length; ++i)
        {
            Vector3 start = pipe.points[i-1].Vector;
            Vector3 delta = pipe.points[i].Vector - start;
            float length = delta.magnitude;
            if (length < .001f) continue;
            GameObject section = Part("Tramo " + i, root.transform);
            section.transform.SetPositionAndRotation(start, Quaternion.LookRotation(delta, Vector3.up));
            view.center = start + delta * .5f;
            if (view.water.Count == 0)
                view.spillPoint = start + delta.normalized * Mathf.Min(1.05f, length * .35f)
                    + Vector3.up * (f * .69f);
            view.shell.Add(AttachMesh(section, Shell(f, f * .83f, length, 2.1f), clay));

            GameObject joint = Part("Manguito", section.transform);
            joint.transform.localPosition = new Vector3(0, 0, length * .55f);
            float jointLength = Mathf.Min(.27f, length * .24f);
            AttachMesh(joint, Shell(f * 1.14f, f * .84f, jointLength, 2.1f), iron);
            GameObject seal = Part("Anillo de unión", joint.transform);
            seal.transform.localPosition = new Vector3(0, 0, jointLength * .38f);
            AttachMesh(seal, Shell(f * 1.21f, f * .86f, jointLength * .25f, 2.1f), concrete);

            BoxCollider collider = section.AddComponent<BoxCollider>();
            collider.center = new Vector3(0, 0, length / 2);
            collider.size = new Vector3(f * 2.5f, f * 2.5f, length);
            GameObject liquid = Part("Agua", section.transform);
            Mesh fluid = NewMesh("Sección mojada");
            AttachMesh(liquid, fluid, water);
            liquid.SetActive(false);
            view.water.Add(fluid);
            view.waterObjects.Add(liquid);
            view.lengths.Add(length);
        }
    }

    private void AddWell(NodeData node)
    {
        Vector3 top = new Vector3(node.x, .02f, node.z);
        GameObject body = Part("Pozo " + node.id);
        body.transform.SetPositionAndRotation(top - Vector3.up * 2.12f, Quaternion.Euler(-90, 0, 0));
        var renderer = AttachMesh(body, Shell(.58f, .46f, 2.10f, 2.1f), concrete);
        if (node.source || node.sink)
        {
            color.SetColor("_Color", node.sink ? new Color(.52f, .35f, .78f) : new Color(.19f, .63f, .68f));
            renderer.SetPropertyBlock(color);
        }
        GameObject collar = Part("Brocal");
        collar.transform.SetPositionAndRotation(top, body.transform.rotation);
        AttachMesh(collar, Shell(.67f, .45f, .12f, 0), iron);
        for (int i = 0; i < 5; ++i)
            Cube("Peldaño del pozo", top + new Vector3(0, -.32f - i * .29f, -.37f),
                new Vector3(.26f, .052f, .105f), iron);

        GameObject asset = Resources.Load<GameObject>("Tapa");
        if (asset)
        {
            GameObject lid = UnityEngine.Object.Instantiate(asset, Root.transform);
            lid.transform.position = top + new Vector3(.72f, .13f, .08f);
        }
        GameObject liquid = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
        liquid.name = "Superficie de agua del pozo " + node.id;
        liquid.transform.SetParent(Root.transform, false);
        liquid.transform.position = top;
        liquid.transform.localScale = new Vector3(.90f, .03f, .90f);
        liquid.GetComponent<Renderer>().sharedMaterial = water;
        liquid.GetComponent<Collider>().enabled = false;
        liquid.SetActive(false);
        Wells.Add(node.id, new WellVisual { water = liquid.transform, overflow = Particles("Rebose " + node.id, top, true) });
    }

    private ParticleSystem Particles(string name, Vector3 where, bool spill, bool exposedPipe = false)
    {
        GameObject obj = Part(name);
        obj.transform.position = where;
        obj.transform.rotation = Quaternion.LookRotation(spill ? Vector3.up : Vector3.down, Vector3.forward);
        var system = obj.AddComponent<ParticleSystem>();
        var main = system.main;
        main.startLifetime = spill ? .65f : 1.10f;
        main.startSpeed = exposedPipe ? new ParticleSystem.MinMaxCurve(.55f, 1.55f)
            : new ParticleSystem.MinMaxCurve(spill ? 2.4f : 12f);
        main.startSize = spill ? new ParticleSystem.MinMaxCurve(.038f, .115f)
            : new ParticleSystem.MinMaxCurve(.055f);
        main.gravityModifier = exposedPipe ? .95f : spill ? 1.4f : 0f;
        main.simulationSpace = ParticleSystemSimulationSpace.World;
        main.maxParticles = spill ? 55 : 3500;
        var shape = system.shape;
        shape.shapeType = spill ? ParticleSystemShapeType.Cone : ParticleSystemShapeType.Box;
        shape.angle = exposedPipe ? 54 : 34;
        shape.scale = spill ? Vector3.one * .20f : new Vector3(90f, 54f, .1f);
        var renderer = system.GetComponent<ParticleSystemRenderer>();
        renderer.sharedMaterial = drops;
        renderer.renderMode = ParticleSystemRenderMode.Stretch;
        renderer.lengthScale = spill ? 2 : 5;
        renderer.shadowCastingMode = ShadowCastingMode.Off;
        Rate(system, 0);
        return system;
    }

    private void PipeOverflow(PipeVisual view, float strength, bool moving)
    {
        if (strength > 0 && !view.spill)
        {
            view.spill = Particles("Agua expulsada en la boca del tramo", view.spillPoint, true, true);
            GameObject patch = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
            patch.name = "Agua acumulada debajo del tramo";
            patch.transform.SetParent(Root.transform, false);
            patch.transform.position = new Vector3(view.spillPoint.x, -2.184f, view.spillPoint.z);
            patch.GetComponent<Renderer>().sharedMaterial = runoff;
            patch.GetComponent<Collider>().enabled = false;
            view.runoff = patch.transform;
        }
        if (!view.spill) return;
        Rate(view.spill, strength > 0 ? 14 + strength * 100 : 0);
        if (strength > 0 && !moving)
        {
            // Una búsqueda directa a un instante muestra el chorro aunque no se reproduzca.
            view.spill.Simulate(.25f, false, true, true);
            view.spill.Pause();
        }
        float width = Mathf.Lerp(.24f, 1.7f, strength);
        view.runoff.localScale = new Vector3(width, .012f, width * .62f);
        view.runoff.gameObject.SetActive(strength > 0);
    }

    private static void Rate(ParticleSystem system, float value)
    {
        var emission = system.emission;
        emission.rateOverTime = value;
        if (value > 0 && !system.isPlaying) system.Play();
        else if (value <= 0 && !system.isStopped)
            system.Stop(true, ParticleSystemStopBehavior.StopEmittingAndClear);
    }

    internal void ShowSurface(bool visible) { surface.SetActive(visible); }

    internal void ShowMinCut(IEnumerable<PipeData> cut, bool visible)
    {
        if (visible && !cutOverlay)
        {
            cutOverlay = Part("Corte mínimo");
            cutMaterial = new Material(Shader.Find("Unlit/Color")) {
                color = new Color(.75f, .56f, 1f)
            };
            foreach (PipeData pipe in cut)
            {
                var trace = Part("Corte · " + pipe.id, cutOverlay.transform).AddComponent<LineRenderer>();
                trace.sharedMaterial = cutMaterial;
                trace.widthMultiplier = .23f;
                trace.numCapVertices = trace.numCornerVertices = 4;
                trace.shadowCastingMode = ShadowCastingMode.Off;
                trace.positionCount = pipe.points.Length;
                for (int i = 0; i < pipe.points.Length; ++i)
                {
                    Vector3 p = pipe.points[i].Vector;
                    trace.SetPosition(i, new Vector3(p.x, .20f, p.z));
                }
            }
        }
        if (cutOverlay) cutOverlay.SetActive(visible);
    }
    internal void Weather(float intensity, bool moving)
    {
        Rate(rain, intensity * 24);
        if (intensity > 0 && !moving) rain.Pause();
    }

    internal void Apply(FrameData frame, Color[] palette, string selected, bool moving, bool transportedColors)
    {
        foreach (PipeVisual view in Pipes.Values)
            foreach (GameObject item in view.waterObjects) item.SetActive(false);
        foreach (WellVisual view in Wells.Values)
        {
            view.water.gameObject.SetActive(false);
            if (frame == null) Rate(view.overflow, 0);
        }
        if (frame == null)
        {
            foreach (var pair in Pipes)
            {
                Tint(pair.Value, pair.Key == selected ? Color.white : clay.color);
                PipeOverflow(pair.Value, 0, false);
            }
            return;
        }

        foreach (PipeFrame pipe in frame.pipes)
        {
            PipeVisual view = Pipes[pipe.id];
            float percentage = transportedColors ? pipe.transported_utilization : pipe.utilization;
            int band = percentage <= 25 ? 0 : percentage <= 50 ? 1 :
                       percentage <= 75 ? 2 : percentage <= 100 ? 3 : 4;
            Tint(view, pipe.id == selected ? Color.Lerp(palette[band], Color.white, .48f) : palette[band]);
            PipeOverflow(view, pipe.spill_strength, moving);
            if (pipe.depth_fraction < .004f) continue;
            for (int i = 0; i < view.water.Count; ++i)
            {
                FillSection(view.water[i], view.radius * .80f, view.lengths[i], pipe.depth_fraction);
                view.waterObjects[i].SetActive(true);
            }
        }
        foreach (NodeFrame node in frame.nodes)
        {
            if (!Wells.TryGetValue(node.id, out WellVisual view)) continue;
            Vector3 p = view.water.position;
            p.y = Mathf.Lerp(-2.08f, .045f, node.depth_fraction);
            view.water.position = p;
            view.water.gameObject.SetActive(node.depth_fraction > .004f);
            Rate(view.overflow, node.spill_strength * 36);
            if (node.spill_strength > 0 && !moving) view.overflow.Pause();
        }
    }

    private void Tint(PipeVisual view, Color tint)
    {
        color.SetColor("_Color", tint);
        foreach (Renderer renderer in view.shell) renderer.SetPropertyBlock(color);
    }

    private static void FillSection(Mesh mesh, float radius, float length, float fill)
    {
        // La cuerda superior es horizontal. El arco inferior sigue la pared interior.
        const int arc = 32;
        float y = Mathf.Lerp(-radius, radius, Mathf.Clamp01(fill) * .998f);
        float edge = Mathf.Asin(y / radius);
        var vertices = new Vector3[(arc + 1) * 2];
        var triangles = new List<int>(12 * arc);
        for (int i = 0; i <= arc; ++i)
        {
            float angle = Mathf.Lerp(Mathf.PI - edge, 2 * Mathf.PI + edge, i / (float)arc);
            float x = radius * Mathf.Cos(angle), height = radius * Mathf.Sin(angle);
            vertices[i*2] = new Vector3(x, height, 0);
            vertices[i*2+1] = new Vector3(x, height, length);
            if (i < arc) Quad(triangles, i*2, i*2+2, i*2+3, i*2+1);
            if (i > 0 && i < arc)
            {
                triangles.Add(0); triangles.Add(i*2+2); triangles.Add(i*2);
                triangles.Add(1); triangles.Add(i*2+1); triangles.Add(i*2+3);
            }
        }
        Quad(triangles, arc*2, 0, 1, arc*2+1);
        SetMesh(mesh, vertices, triangles);
    }
}

internal sealed class PipeHit : MonoBehaviour { internal string id; }
