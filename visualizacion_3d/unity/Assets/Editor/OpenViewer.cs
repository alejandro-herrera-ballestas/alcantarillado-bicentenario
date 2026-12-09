using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

public static class OpenViewer
{
    private const string ScenePath = "Assets/Bicentenario.unity";

    [MenuItem("Bicentenario/Abrir maqueta")]
    public static void Open()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode ||
            !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
        PrepareScene();
        EditorApplication.isPlaying = true;
    }

    public static void PrepareScene()
    {
        if (AssetDatabase.LoadAssetAtPath<SceneAsset>(ScenePath) == null)
        {
            Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.SaveScene(scene, ScenePath);
        }
        else
        {
            EditorSceneManager.OpenScene(ScenePath, OpenSceneMode.Single);
        }
    }

    [MenuItem("Bicentenario/Compilar visor Windows")]
    public static void BuildWindows()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode) return;
        bool untitled = string.IsNullOrEmpty(SceneManager.GetActiveScene().path);
        if (untitled && !Application.isBatchMode &&
            !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
        untitled = string.IsNullOrEmpty(SceneManager.GetActiveScene().path);
        string scenePath = AssetDatabase.GenerateUniqueAssetPath("Assets/BicentenarioBuild.unity");
        Scene scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene,
            untitled ? NewSceneMode.Single : NewSceneMode.Additive);
        var settings = new SerializedObject(AssetDatabase.LoadAllAssetsAtPath("ProjectSettings/GraphicsSettings.asset")[0]);
        SerializedProperty included = settings.FindProperty("m_AlwaysIncludedShaders");
        UnityEngine.Object[] original = Enumerable.Range(0, included.arraySize)
            .Select(i => included.GetArrayElementAtIndex(i).objectReferenceValue).ToArray();
        try
        {
            if (!EditorSceneManager.SaveScene(scene, scenePath))
                throw new IOException("No se pudo guardar la escena temporal del visor.");
            foreach (string name in new[] { "Standard", "Particles/Standard Unlit", "Unlit/Color" })
            {
                Shader shader = Shader.Find(name);
                if (!shader) throw new InvalidOperationException("Shader no disponible: " + name);
                if (Array.IndexOf(original, shader) >= 0) continue;
                included.GetArrayElementAtIndex(included.arraySize++).objectReferenceValue = shader;
            }
            settings.ApplyModifiedPropertiesWithoutUndo();
            Directory.CreateDirectory("Build");
            BuildReport report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { scenePath },
                locationPathName = "Build/Bicentenario.exe",
                target = BuildTarget.StandaloneWindows64,
            });
            if (report.summary.result != BuildResult.Succeeded)
                throw new InvalidOperationException("La compilación del visor terminó con " + report.summary.result);
            Debug.Log("Visor Windows generado en Build/Bicentenario.exe");
        }
        finally
        {
            included.arraySize = original.Length;
            for (int i = 0; i < original.Length; ++i)
                included.GetArrayElementAtIndex(i).objectReferenceValue = original[i];
            settings.ApplyModifiedPropertiesWithoutUndo();
            if (untitled) EditorSceneManager.NewScene(NewSceneSetup.DefaultGameObjects, NewSceneMode.Single);
            else EditorSceneManager.CloseScene(scene, true);
            AssetDatabase.DeleteAsset(scenePath);
        }
    }
}
