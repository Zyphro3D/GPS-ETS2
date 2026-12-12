/* Hôte Python du GPS : fait tourner l'interpréteur livré (python312.dll, dans le même dossier) sous le nom et l'icône du GPS,
   au lieu de « pythonw.exe » dans le Gestionnaire des tâches. Même rôle que pythonw.exe : sous-système fenêtré (pas de console), arguments passés tels quels.
   Compilé par build/exe.sh : ZGPSMoteur.exe. */
#include <windows.h>
#include <shellapi.h>

typedef int (*py_main_t)(int, wchar_t **);

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR cmd, int show) {
  (void)inst; (void)prev; (void)cmd; (void)show;
  wchar_t dll[MAX_PATH * 2];
  DWORD n = GetModuleFileNameW(NULL, dll, MAX_PATH * 2);
  while (n > 0 && dll[n - 1] != L'\\') n--;
  if (n == 0 || n + 16 >= MAX_PATH * 2) return 120;
  lstrcpyW(dll + n, L"python312.dll");
  HMODULE py = LoadLibraryExW(dll, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
  if (!py) return 121;
  py_main_t py_main = (py_main_t)GetProcAddress(py, "Py_Main");
  if (!py_main) return 122;
  int argc = 0;
  wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
  if (!argv) return 123;
  return py_main(argc, argv);
}
