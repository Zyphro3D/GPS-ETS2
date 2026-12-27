// ZGPS.exe : programme du GPS Zyphro pour ETS2 / ATS (Windows), celui que le joueur lance.
// 1. une seule instance : un second lancement ramène la fenêtre au premier plan ;
// 2. lance le moteur Python caché (python\ZGPSMoteur.exe app\launcher.py --fenetre) dans un objet tâche : il s'arrête avec ZGPS.exe, même en cas de plantage ;
// 3. fenêtre WebView2 : écran d'attente, puis la page du PC (http://127.0.0.1:<port>/pc) dès que le moteur écrit « ZGPS-PRET <port> » sur sa sortie ;
// 4. la croix range la fenêtre dans la zone de notification (le GPS continue) ; « Quitter » dans le menu de l'icône arrête tout.
// Dossier attendu : ZGPS.exe, python\ (Python embarqué + ZGPSMoteur.exe), app\, plugin\ ; créés au besoin : donnees\ (profil WebView2, journal), cartes\.
// 5. mise à jour : le moteur s'arrête avec le code 42, l'échange des dossiers est fait ici (maj.h), puis ZGPS.exe se relance.
// Codes de sortie : 0 normal ou instance déjà ouverte ; 3 WebView2 absent.
// Bibliothèque : webview (MIT, https://github.com/webview/webview) ; en-têtes WebView2 (Microsoft, BSD-3). Construit par build/exe.sh.
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <shlwapi.h>
// comme zcoach_win.cc : webview 0.12 range le profil WebView2 dans %APPDATA%\<nom de l'exe> et ignore WEBVIEW2_USER_DATA_FOLDER ;
// on remplace son seul PathCombineW pour garder le profil dans donnees\ (tout part avec le dossier du GPS)
static LPWSTR zg_profil(LPWSTR out, LPCWSTR dir, LPCWSTR file) {
  DWORD n = GetEnvironmentVariableW(L"WEBVIEW2_USER_DATA_FOLDER", out, MAX_PATH);
  return n > 0 && n < MAX_PATH ? out : PathCombineW(out, dir, file);
}
#define PathCombineW zg_profil
#include "webview/webview.h"
#undef PathCombineW
#include <shellapi.h>
#include <shobjidl.h>
#include <string>
#include <thread>
#include <atomic>
#include "maj.h"

static const wchar_t *TITLE = L"GPS Zyphro";
static const wchar_t *MUTEX = L"Local\\Zyphro.ZGPS";
static const UINT WM_TRAY = WM_APP + 1;

static webview::webview *g_wv = nullptr;
static HWND g_hwnd = nullptr;
static WNDPROC g_lib_proc = nullptr;
static NOTIFYICONDATAW g_nid = {};
static bool g_told = false;            // bulle « le GPS continue » déjà montrée
static std::wstring g_dir, g_journal;  // dossier du GPS, journal du moteur
static std::atomic<int> g_port{0};
static std::atomic<bool> g_relance{false};  // relancer ZGPS.exe en sortant (mise à jour ou retour en arrière)
static HANDLE g_job = nullptr;
static const DWORD CODE_MAJ = 42;  // app/update.py, CODE_SORTIE
static UINT g_taskbar = 0;             // « TaskbarCreated » : l'Explorateur a redémarré, l'icône est à remettre

static std::string utf8(const std::wstring &w) {
  if (w.empty()) return "";
  int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), nullptr, 0, nullptr, nullptr);
  std::string s(n, 0);
  WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr, nullptr);
  return s;
}

// journal de la fenêtre (donnees\fenetre.txt) : quelques lignes par lancement, pour comprendre un démarrage raté
static void note(const std::string &msg) {
  if (g_dir.empty()) return;
  HANDLE f = CreateFileW((g_dir + L"\\donnees\\fenetre.txt").c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_ALWAYS, 0, nullptr);
  if (f == INVALID_HANDLE_VALUE) return;
  SYSTEMTIME t;
  GetLocalTime(&t);
  char h[32];
  wsprintfA(h, "%02d:%02d:%02d.%03d ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
  std::string line = h + msg + "\r\n";
  DWORD n;
  WriteFile(f, line.data(), (DWORD)line.size(), &n, nullptr);
  CloseHandle(f);
}

static std::string html_esc(const std::string &s) {
  std::string o;
  for (char c : s) o += c == '<' ? "&lt;" : c == '>' ? "&gt;" : c == '&' ? "&amp;" : std::string(1, c);
  return o;
}

// Interface en anglais ? Le choix fait sur la page du PC (donnees\affichage.json), sinon la langue de Windows.
static bool anglais() {
  std::string s;
  HANDLE f = CreateFileW((g_dir + L"\\donnees\\affichage.json").c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
  if (f != INVALID_HANDLE_VALUE) {
    char b[4096];
    DWORD n = 0;
    if (ReadFile(f, b, sizeof b, &n, nullptr)) s.assign(b, n);
    CloseHandle(f);
  }
  if (s.find("\"langue\": \"en\"") != std::string::npos) return true;
  if (s.find("\"langue\": \"fr\"") != std::string::npos) return false;
  return PRIMARYLANGID(GetUserDefaultUILanguage()) != LANG_FRENCH;
}
template <class C> static const C *tr(const C *fr, const C *en) { return anglais() ? en : fr; }

// écran d'attente et écran d'erreur : page fixe, sans script ni ressource extérieure
static std::string page(const std::string &title, const std::string &text, bool spin) {
  return std::string("<!DOCTYPE html><html lang=") + tr("fr", "en") + "><meta charset=utf-8><title>GPS Zyphro</title><style>"
         "html,body{margin:0;height:100%;background:#16202b;color:#e8eef5;font:18px/1.45 'Segoe UI',system-ui,sans-serif}"
         "body{display:flex;align-items:center;justify-content:center}main{max-width:36rem;padding:2rem;text-align:center}"
         "h1{font-size:1.5rem;margin:.8rem 0}p{color:#9fb0c3;margin:.4rem 0}code{color:#e8eef5;word-break:break-all}"
         ".s{width:42px;height:42px;margin:auto;border:4px solid #26323f;border-top-color:#3ddc84;border-radius:50%;animation:r 1s linear infinite}"
         "@keyframes r{to{transform:rotate(360deg)}}@media (prefers-reduced-motion:reduce){.s{animation:none}}</style><main>" +
         (spin ? std::string("<div class=s role=progressbar aria-label='") + tr("Démarrage", "Starting") + "'></div>" : "") + "<h1>" + html_esc(title) + "</h1><p>" + text + "</p></main></html>";
}

static void show_window() {
  if (!g_hwnd) return;
  ShowWindow(g_hwnd, IsIconic(g_hwnd) ? SW_RESTORE : SW_SHOW);
  SetForegroundWindow(g_hwnd);
}

static void quit() {
  Shell_NotifyIconW(NIM_DELETE, &g_nid);
  if (g_wv) g_wv->terminate();
}

static void tray_menu() {
  HMENU menu = CreatePopupMenu();
  AppendMenuW(menu, MF_STRING, 1, tr(L"Ouvrir le GPS", L"Open the GPS"));
  AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
  AppendMenuW(menu, MF_STRING, 2, tr(L"Quitter le GPS", L"Quit the GPS"));
  SetMenuDefaultItem(menu, 1, FALSE);
  POINT p;
  GetCursorPos(&p);
  SetForegroundWindow(g_hwnd);  // sans cela le menu ne se ferme pas quand on clique ailleurs
  int cmd = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, p.x, p.y, 0, g_hwnd, nullptr);
  DestroyMenu(menu);
  if (cmd == 1) show_window();
  else if (cmd == 2) quit();
}

static LRESULT CALLBACK WndProc(HWND h, UINT m, WPARAM w, LPARAM l) {
  if (m == WM_CLOSE) {  // la croix range la fenêtre : le GPS continue pour le téléphone
    ShowWindow(h, SW_HIDE);
    if (!g_told) {
      g_told = true;
      g_nid.uFlags = NIF_INFO;
      lstrcpynW(g_nid.szInfoTitle, tr(L"Le GPS continue", L"The GPS keeps running"), 64);
      lstrcpynW(g_nid.szInfo, tr(L"Il reste ici, près de l'horloge. Clic droit sur l'icône : Quitter.", L"It stays here, near the clock. Right-click the icon: Quit."), 256);
      g_nid.dwInfoFlags = NIIF_USER | NIIF_LARGE_ICON;
      Shell_NotifyIconW(NIM_MODIFY, &g_nid);
      g_nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    }
    return 0;
  }
  if (m == WM_TRAY) {
    UINT ev = LOWORD(l);
    if (ev == WM_LBUTTONUP || ev == NIN_SELECT || ev == NIN_KEYSELECT) show_window();
    else if (ev == WM_RBUTTONUP || ev == WM_CONTEXTMENU) tray_menu();
    return 0;
  }
  if (m == WM_ENDSESSION && w) quit();
  if (g_taskbar && m == g_taskbar) {
    Shell_NotifyIconW(NIM_ADD, &g_nid);
    Shell_NotifyIconW(NIM_SETVERSION, &g_nid);
  }
  // changement d'écran (autre échelle) : le rectangle proposé par Windows, comme zcoach_win.cc
  if (m == 0x02E4 /*WM_GETDPISCALEDSIZE*/) return FALSE;
  if (m == 0x02E0 /*WM_DPICHANGED*/) {
    if (const RECT *r = reinterpret_cast<const RECT *>(l))
      SetWindowPos(h, nullptr, r->left, r->top, r->right - r->left, r->bottom - r->top, SWP_NOZORDER | SWP_NOACTIVATE);
    return 0;
  }
  return CallWindowProcW(g_lib_proc, h, m, w, l);
}

static void show_page(const std::string &html) {
  if (g_wv) g_wv->dispatch([html] { g_wv->set_html(html); });
}

// lit la sortie du moteur : « ZGPS-PRET <port> » ouvre la page du PC ; fin de la sortie = moteur arrêté
static void watch_engine(HANDLE out, HANDLE proc) {
  std::string buf;
  char b[512];
  DWORD n;
  while (ReadFile(out, b, sizeof b, &n, nullptr) && n > 0) {
    buf.append(b, n);
    size_t e;
    while ((e = buf.find('\n')) != std::string::npos) {
      std::string line = buf.substr(0, e);
      buf.erase(0, e + 1);
      if (line.rfind("ZGPS-PRET ", 0) == 0 && g_port == 0) {
        int p = atoi(line.c_str() + 10);
        if (p > 0 && p < 65536) {
          g_port = p;
          note("moteur prêt, port " + std::to_string(p));
          maj_valider(g_dir);
          std::string url = "http://127.0.0.1:" + std::to_string(p) + "/pc";
          if (g_wv) g_wv->dispatch([url] { note("navigation : " + url); g_wv->navigate(url); });
        }
      }
    }
    if (buf.size() > 65536) buf.clear();
  }
  WaitForSingleObject(proc, 3000);
  DWORD code = 0;
  GetExitCodeProcess(proc, &code);
  note("sortie du moteur fermée, code " + std::to_string(code));
  bool essai = !g_port && maj_en_essai(g_dir);
  if (code == CODE_MAJ || essai) {
    show_page(page(essai ? tr("Retour à la version précédente…", "Going back to the previous version…") : tr("Mise à jour du GPS…", "Updating the GPS…"), tr("Le GPS va se relancer tout seul.", "The GPS will restart by itself."), true));
    TerminateJobObject(g_job, 0);  // une carte en construction tiendrait les dossiers python et app
    bool ok = essai ? maj_revenir(g_dir) : maj_appliquer(g_dir);
    note(std::string(essai ? "retour en arrière : " : "mise à jour : ") + (ok ? "faite" : "échec"));
    if (ok || !essai) {  // mise à jour ratée : l'ancienne version a été remise, on la relance
      g_relance = true;
      if (g_wv) g_wv->dispatch([] { quit(); });
      return;
    }
  }
  show_page(page(g_port ? tr("Le GPS s'est arrêté", "The GPS has stopped") : tr("Le GPS n'a pas pu démarrer", "The GPS could not start"),
                 std::string(tr("Ferme cette fenêtre puis relance ZGPS. Si le problème revient, envoie ce fichier : <code>", "Close this window, then restart ZGPS. If the problem comes back, send this file: <code>")) + html_esc(utf8(g_journal)) +
                     "</code> (code " + std::to_string(code) + ").",
                 false));
}

static bool start_engine(HANDLE job, HANDLE &out_read, HANDLE &proc) {
  std::wstring py = g_dir + L"\\python\\ZGPSMoteur.exe", app = g_dir + L"\\app\\launcher.py";
  if (GetFileAttributesW(py.c_str()) == INVALID_FILE_ATTRIBUTES) py = g_dir + L"\\python\\pythonw.exe";
  SECURITY_ATTRIBUTES sa = {sizeof sa, nullptr, TRUE};
  HANDLE rd, wr;
  if (!CreatePipe(&rd, &wr, &sa, 0)) return false;
  SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0);
  HANDLE nul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
  STARTUPINFOW si = {sizeof si};
  si.dwFlags = STARTF_USESTDHANDLES;
  si.hStdInput = nul;
  si.hStdOutput = wr;
  si.hStdError = wr;
  PROCESS_INFORMATION pi = {};
  std::wstring cmd = L"\"" + py + L"\" -X utf8 \"" + app + L"\" --fenetre";
  BOOL ok = CreateProcessW(py.c_str(), &cmd[0], nullptr, nullptr, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, g_dir.c_str(), &si, &pi);
  CloseHandle(wr);
  if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
  if (!ok) {
    CloseHandle(rd);
    return false;
  }
  AssignProcessToJobObject(job, pi.hProcess);  // avant tout code du moteur : ses sous-processus (construction de la carte) sont dans la tâche aussi
  ResumeThread(pi.hThread);
  CloseHandle(pi.hThread);
  out_read = rd;
  proc = pi.hProcess;
  return true;
}

// rend l'instance unique puis relance ZGPS.exe (celui qui est maintenant à sa place)
static void relancer(HANDLE mutex) {
  ReleaseMutex(mutex);
  CloseHandle(mutex);
  std::wstring exe = g_dir + L"\\ZGPS.exe", cmd = L"\"" + exe + L"\"";
  STARTUPINFOW si = {sizeof si};
  PROCESS_INFORMATION pi = {};
  if (!CreateProcessW(exe.c_str(), &cmd[0], nullptr, nullptr, FALSE, 0, nullptr, g_dir.c_str(), &si, &pi)) {
    note("relance impossible, code " + std::to_string(GetLastError()));
    return;
  }
  CloseHandle(pi.hThread);
  CloseHandle(pi.hProcess);
}

int WINAPI WinMain(HINSTANCE inst, HINSTANCE, LPSTR, int) {
  typedef BOOL(WINAPI * SetCtx)(HANDLE);
  if (HMODULE u = GetModuleHandleW(L"user32.dll"))
    if (SetCtx f = (SetCtx)GetProcAddress(u, "SetProcessDpiAwarenessContext")) f((HANDLE)-4);
  HANDLE mutex = CreateMutexW(nullptr, TRUE, MUTEX);
  if (GetLastError() == ERROR_ALREADY_EXISTS) {  // déjà lancé : on ramène sa fenêtre (cachée dans la zone de notification ou non)
    if (HWND h = FindWindowW(L"webview", TITLE)) {
      ShowWindow(h, IsIconic(h) ? SW_RESTORE : SW_SHOW);
      SetForegroundWindow(h);
    }
    return 0;
  }
  SetCurrentProcessExplicitAppUserModelID(L"Zyphro.ZGPS");
  wchar_t me[MAX_PATH * 2];
  DWORD n = GetModuleFileNameW(nullptr, me, MAX_PATH * 2);
  g_dir.assign(me, n);
  g_dir = g_dir.substr(0, g_dir.find_last_of(L'\\'));
  std::wstring data = g_dir + L"\\donnees";
  CreateDirectoryW(data.c_str(), nullptr);
  g_journal = data + L"\\journal.txt";
  SetEnvironmentVariableW(L"WEBVIEW2_USER_DATA_FOLDER", (data + L"\\webview").c_str());
  // fenêtre cachée ou derrière le jeu : le moteur de page ne doit pas ralentir ses minuteurs (liaison avec le téléphone)
  SetEnvironmentVariableW(L"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                          L"--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows "
                          L"--disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling,Translate");
  if (maj_au_lancement(g_dir)) {
    note("mise à jour reprise ou retirée au lancement");
    relancer(mutex);
    return 0;
  }
  HANDLE job = g_job = CreateJobObjectW(nullptr, nullptr);
  JOBOBJECT_EXTENDED_LIMIT_INFORMATION lim = {};
  lim.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
  SetInformationJobObject(job, JobObjectExtendedLimitInformation, &lim, sizeof lim);
  HANDLE out = nullptr, proc = nullptr;
  bool started = start_engine(job, out, proc);
  note(started ? "--- lancement : moteur démarré" : "--- lancement : moteur introuvable");
  try {
    webview::webview wv(false, nullptr);
    g_wv = &wv;
    wv.set_title(utf8(TITLE));
    wv.set_size(1180, 820, WEBVIEW_HINT_NONE);
    if (auto r = wv.window(); r.ok()) {
      g_hwnd = (HWND)r.value();
      HICON big = (HICON)LoadImageW(inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetrics(SM_CXICON), GetSystemMetrics(SM_CYICON), 0);
      HICON small_ = (HICON)LoadImageW(inst, MAKEINTRESOURCEW(1), IMAGE_ICON, GetSystemMetrics(SM_CXSMICON), GetSystemMetrics(SM_CYSMICON), 0);
      if (big) SendMessageW(g_hwnd, WM_SETICON, ICON_BIG, (LPARAM)big);
      if (small_) SendMessageW(g_hwnd, WM_SETICON, ICON_SMALL, (LPARAM)small_);
      g_lib_proc = (WNDPROC)SetWindowLongPtrW(g_hwnd, GWLP_WNDPROC, (LONG_PTR)WndProc);
      g_nid.cbSize = sizeof g_nid;
      g_nid.hWnd = g_hwnd;
      g_nid.uID = 1;
      g_nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
      g_nid.uCallbackMessage = WM_TRAY;
      g_nid.hIcon = small_ ? small_ : LoadIconW(nullptr, MAKEINTRESOURCEW(32512));
      lstrcpynW(g_nid.szTip, TITLE, 64);
      Shell_NotifyIconW(NIM_ADD, &g_nid);
      g_nid.uVersion = NOTIFYICON_VERSION_4;
      Shell_NotifyIconW(NIM_SETVERSION, &g_nid);
      g_taskbar = RegisterWindowMessageW(L"TaskbarCreated");
    }
    if (started) {
      wv.set_html(page(tr("Démarrage du GPS…", "Starting the GPS…"), tr("Quelques secondes.", "A few seconds."), true));
      std::thread(watch_engine, out, proc).detach();
    } else {
      wv.set_html(page(tr("Le GPS n'a pas pu démarrer", "The GPS could not start"), tr("Le dossier python est introuvable ou incomplet : décompresse à nouveau le GPS, en gardant tous ses dossiers.", "The python folder is missing or incomplete: extract the GPS again, keeping all its folders."), false));
    }
    note("fenêtre prête");
    wv.run();
    note("fin de la fenêtre");
    g_wv = nullptr;  // le fil du moteur ne doit plus toucher la fenêtre détruite
  } catch (const std::exception &e) {
    note(std::string("WebView2 en échec : ") + e.what());
    Shell_NotifyIconW(NIM_DELETE, &g_nid);
    MessageBoxW(nullptr, tr(L"Le GPS a besoin de Microsoft Edge WebView2, présent d'office sur Windows 10 et 11. Installe « WebView2 Runtime » depuis le site de Microsoft, puis relance ZGPS.", L"The GPS needs Microsoft Edge WebView2, built into Windows 10 and 11. Install “WebView2 Runtime” from the Microsoft website, then restart ZGPS."),
                TITLE, MB_ICONWARNING);
    return 3;
  }
  Shell_NotifyIconW(NIM_DELETE, &g_nid);
  CloseHandle(job);  // arrête le moteur et ses sous-processus
  if (g_relance) relancer(mutex);
  else ReleaseMutex(mutex);
  return 0;
}
