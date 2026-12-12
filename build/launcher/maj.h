// Échange des dossiers lors d'une mise à jour (paquet déjà contrôlé et rangé dans maj\nouveau par app/update.py).
//   maj\nouveau  nouvelle version ; maj\ancien  version remplacée ; maj\echec  version retirée parce qu'elle ne démarrait pas ;
//   maj\echange.txt  échange commencé ; maj\retour.txt  retour commencé (repris au lancement après une coupure) ;
//   maj\essai.txt  nouvelle version pas encore démarrée une fois (vide, puis « x » à son premier lancement).
// Seuls les noms présents dans le paquet sont remplacés : donnees\, cartes\ et les fichiers du joueur restent en place.
#pragma once
#include <windows.h>
#include <algorithm>
#include <string>
#include <vector>

static bool maj_existe(const std::wstring &p) { return GetFileAttributesW(p.c_str()) != INVALID_FILE_ATTRIBUTES; }

static void maj_ecrire(const std::wstring &p, const char *txt) {
  HANDLE f = CreateFileW(p.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_FLAG_WRITE_THROUGH, nullptr);
  if (f == INVALID_HANDLE_VALUE) return;
  DWORD n;
  if (*txt) WriteFile(f, txt, (DWORD)strlen(txt), &n, nullptr);
  CloseHandle(f);
}

// un antivirus ou un processus qui finit de s'arrêter peut tenir un fichier quelques secondes
static bool maj_deplacer(const std::wstring &a, const std::wstring &b) {
  for (int i = 0; i < 40; i++) {
    if (MoveFileExW(a.c_str(), b.c_str(), MOVEFILE_WRITE_THROUGH)) return true;
    DWORD e = GetLastError();
    if (e != ERROR_ACCESS_DENIED && e != ERROR_SHARING_VIOLATION && e != ERROR_LOCK_VIOLATION) return false;
    Sleep(250);
  }
  return false;
}

static std::vector<std::wstring> maj_lister(const std::wstring &d) {
  std::vector<std::wstring> v;
  WIN32_FIND_DATAW f;
  HANDLE h = FindFirstFileW((d + L"\\*").c_str(), &f);
  if (h == INVALID_HANDLE_VALUE) return v;
  do {
    std::wstring n = f.cFileName;
    if (n != L"." && n != L"..") v.push_back(n);
  } while (FindNextFileW(h, &f));
  FindClose(h);
  // ZGPS.exe en dernier : tant que l'échange n'est pas fini, le programme capable de le reprendre est en place
  std::stable_partition(v.begin(), v.end(), [](const std::wstring &n) { return lstrcmpiW(n.c_str(), L"ZGPS.exe") != 0; });
  return v;
}

// met en place tout ce que contient src ; ce qui était là part dans garde. Peut être relancé après une coupure.
static bool maj_echanger(const std::wstring &dir, const std::wstring &src, const std::wstring &garde) {
  CreateDirectoryW(garde.c_str(), nullptr);
  for (const auto &n : maj_lister(src)) {
    std::wstring ici = dir + L"\\" + n;
    if (maj_existe(ici) && !maj_deplacer(ici, garde + L"\\" + n)) return false;
    if (!maj_deplacer(src + L"\\" + n, ici)) return false;
  }
  return true;
}

// nouvelle version en place ; en cas d'échec, l'ancienne est remise et la fonction rend false
static bool maj_appliquer(const std::wstring &dir) {
  std::wstring m = dir + L"\\maj";
  if (!maj_existe(m + L"\\nouveau")) return false;
  maj_ecrire(m + L"\\echange.txt", "");
  bool ok = maj_echanger(dir, m + L"\\nouveau", m + L"\\ancien");
  if (ok) maj_ecrire(m + L"\\essai.txt", "");
  else maj_echanger(dir, m + L"\\ancien", m + L"\\nouveau");
  DeleteFileW((m + L"\\echange.txt").c_str());
  return ok;
}

static bool maj_revenir(const std::wstring &dir) {
  std::wstring m = dir + L"\\maj";
  if (!maj_existe(m + L"\\ancien")) return false;
  maj_ecrire(m + L"\\retour.txt", "");
  if (!maj_echanger(dir, m + L"\\ancien", m + L"\\echec")) return false;  // retour.txt reste : repris au prochain lancement
  DeleteFileW((m + L"\\essai.txt").c_str());
  DeleteFileW((m + L"\\retour.txt").c_str());
  return true;
}

// au lancement : reprend un échange coupé, ou retire une version qui n'a jamais démarré. true : relancer ZGPS.exe
static bool maj_au_lancement(const std::wstring &dir) {
  std::wstring m = dir + L"\\maj", essai = m + L"\\essai.txt";
  if (maj_existe(m + L"\\retour.txt")) return maj_revenir(dir);
  if (maj_existe(m + L"\\echange.txt")) return maj_appliquer(dir);
  WIN32_FILE_ATTRIBUTE_DATA a;
  if (!GetFileAttributesExW(essai.c_str(), GetFileExInfoStandard, &a)) return false;
  if (a.nFileSizeLow > 0) return maj_revenir(dir);
  maj_ecrire(essai, "x");
  return false;
}

static bool maj_en_essai(const std::wstring &dir) { return maj_existe(dir + L"\\maj\\essai.txt"); }
static void maj_valider(const std::wstring &dir) { DeleteFileW((dir + L"\\maj\\essai.txt").c_str()); }
