// Plugin de télémétrie ETS2 pour le GPS Zyphro : publie l'état du camion et de la mission
// dans la mémoire partagée Local\ZGpsEts2 (structure zgps_t, lue par app/telemetry.py).
// Construit sur le SDK officiel SCS (licence MIT, en-têtes non redistribués ici : build/plugin.sh les télécharge).
#include <windows.h>
#include <cstring>
#include <cstdio>
#include "scssdk_telemetry.h"
#include "eurotrucks2/scssdk_eut2.h"
#include "eurotrucks2/scssdk_telemetry_eut2.h"
#include "amtrucks/scssdk_ats.h"
#include "common/scssdk_telemetry_common_configs.h"
#include "common/scssdk_telemetry_common_channels.h"
#include "common/scssdk_telemetry_truck_common_channels.h"
#include "common/scssdk_telemetry_trailer_common_channels.h"
#include "common/scssdk_telemetry_job_common_channels.h"

#pragma pack(push, 1)
struct zgps_t {
    unsigned int magic;      // 'ZGP1'
    unsigned int version;    // 4 (3 : sans les lignes d'autocar ; 2 : sans local_scale ; 1 : sans l'ordinateur de bord)
    volatile unsigned int seq; // impair pendant l'écriture (lecture : relire si seq change ou est impair)
    unsigned int paused;
    double x, y, z;          // position monde (m), repère SCS : x est, z sud, y haut
    float heading, pitch, roll; // fraction de tour (0..1), heading 0 = nord, sens anti-horaire
    float speed;             // m/s, négatif en marche arrière
    float speed_limit;       // m/s, 0 si inconnue
    float nav_distance;      // m restants selon le GPS du jeu
    float nav_time;          // s restants selon le GPS du jeu
    unsigned int game_time;  // minutes de jeu depuis le début
    unsigned int on_job;
    unsigned long long income;
    unsigned int delivery_time; // minute de jeu limite
    unsigned int planned_km;
    float cargo_mass;        // kg
    char src_city[64], src_company[64], dst_city[64], dst_company[64], cargo[64];
    // version 2 (11/12/2026) : ordinateur de bord ; valeurs inconnues = NO_VALUE (entiers) ou -1 (flottants)
    int rest_stop;           // minutes de jeu avant la prochaine pause (fatigue)
    int mandatory_break;     // minutes de jeu avant la pause obligatoire
    float fuel, fuel_range, fuel_capacity;  // litres, km, litres
    float wear_engine, wear_transmission, wear_cabin, wear_chassis, wear_wheels;  // 0..1
    unsigned int trailer_connected;
    float trailer_wear_chassis, trailer_wear_body, trailer_wear_wheels, cargo_damage;  // 0..1
    // version 3 (18/12/2026) : echelle locale de la carte (canal local.scale : 1 s reelle = local_scale s de jeu,
    // ~19 hors agglomeration, moins en ville) ; -1 si le jeu ne fournit pas le canal (carte au 1:1)
    float local_scale;
    // version 4 (23/12/2026) : genre de mission et lignes d'autocar (config "bus_job" du SDK 1.17) ;
    // jetons de la destination (les noms affiches dependent de la langue du jeu)
    unsigned int job_kind;   // 0 aucune, 1 fret ("job"), 2 vehicules ("car_job"), 3 ligne d'autocar ("bus_job")
    char dst_city_id[64], dst_company_id[64];
    unsigned int bus_stages, bus_stage;  // nombre d'etapes de la ligne, etape en cours (0 = premiere)
    char bus_stop_type[32], bus_stop_id[64], bus_stop_name[64];  // arret de destination de l'etape en cours
    unsigned int bus_arrival; // minute de jeu prevue a cet arret (0 si inconnue)
};
#pragma pack(pop)
// Format d'echange avec app/telemetry.py (FMT4) : toute taille differente casserait la lecture.
static_assert(sizeof(zgps_t) == 784, "zgps_t : taille attendue par app/telemetry.py (FMT4)");

static HANDLE g_map = nullptr;
static zgps_t *g = nullptr;
static zgps_t g_work;        // copie de travail, recopiée en bloc à chaque fin de trame

static scs_log_t g_log = nullptr;

static void copy_str(char *dst, const char *src, size_t n = 64) { strncpy(dst, src ? src : "", n - 1); dst[n - 1] = 0; }

static SCSAPI_VOID on_placement(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t) {
    if (!v) return;
    g_work.x = v->value_dplacement.position.x; g_work.y = v->value_dplacement.position.y; g_work.z = v->value_dplacement.position.z;
    g_work.heading = v->value_dplacement.orientation.heading; g_work.pitch = v->value_dplacement.orientation.pitch; g_work.roll = v->value_dplacement.orientation.roll;
}
static SCSAPI_VOID on_float(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t ctx) {
    *static_cast<float *>(ctx) = v ? v->value_float.value : 0.0f;
}
static SCSAPI_VOID on_u32(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t ctx) {
    *static_cast<unsigned int *>(ctx) = v ? v->value_u32.value : 0u;
}

static const int NO_VALUE = 0x7FFFFFFF;
static SCSAPI_VOID on_s32(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t ctx) {
    *static_cast<int *>(ctx) = v ? v->value_s32.value : NO_VALUE;
}
static SCSAPI_VOID on_wear(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t ctx) {
    *static_cast<float *>(ctx) = v ? v->value_float.value : -1.0f;
}
static SCSAPI_VOID on_bool(const scs_string_t, const scs_u32_t, const scs_value_t *const v, const scs_context_t ctx) {
    *static_cast<unsigned int *>(ctx) = v && v->value_bool.value ? 1u : 0u;
}
static SCSAPI_VOID on_frame_end(const scs_event_t, const void *const, const scs_context_t) {
    if (!g) return;
    g->seq = g->seq + 1; MemoryBarrier();
    unsigned int seq = g->seq;
    memcpy(reinterpret_cast<char *>(g) + 12, reinterpret_cast<char *>(&g_work) + 12, sizeof(zgps_t) - 12);
    MemoryBarrier(); g->seq = seq + 1;
}
static SCSAPI_VOID on_pause(const scs_event_t ev, const void *const, const scs_context_t) {
    g_work.paused = (ev == SCS_TELEMETRY_EVENT_paused) ? 1u : 0u;
}
static void clear_job() {
    g_work.on_job = 0; g_work.job_kind = 0; g_work.income = 0; g_work.delivery_time = 0; g_work.planned_km = 0; g_work.cargo_mass = 0;
    g_work.src_city[0] = g_work.src_company[0] = g_work.dst_city[0] = g_work.dst_company[0] = g_work.cargo[0] = 0;
    g_work.dst_city_id[0] = g_work.dst_company_id[0] = 0;
    g_work.bus_stages = g_work.bus_stage = g_work.bus_arrival = 0;
    g_work.bus_stop_type[0] = g_work.bus_stop_id[0] = g_work.bus_stop_name[0] = 0;
}

// Ligne d'autocar : les attributs d'arret sont indexes par etape ; on garde l'etape en cours.
static const unsigned int MAX_STAGES = 64;
static struct { char type[32], id[64], name[64], src[64]; unsigned int arrival; } g_stages[MAX_STAGES];
static void on_bus_job(const scs_telemetry_configuration_t *info) {
    memset(g_stages, 0, sizeof g_stages);
    unsigned int current = 0;
    for (const scs_named_value_t *a = info->attributes; a->name; ++a) {
        const char *n = a->name; const scs_value_t &v = a->value; const unsigned int i = a->index;
        if (g_log) {  // relevé complet dans game.log.txt : les genres d'arrêt ne sont pas documentés par le SDK
            char line[256];
            if (v.type == SCS_VALUE_TYPE_string) snprintf(line, sizeof line, "zgps_ets2: bus_job %s[%d] = %s", n, (int)i, v.value_string.value ? v.value_string.value : "");
            else if (v.type == SCS_VALUE_TYPE_u32) snprintf(line, sizeof line, "zgps_ets2: bus_job %s[%d] = %u", n, (int)i, v.value_u32.value);
            else if (v.type == SCS_VALUE_TYPE_u64) snprintf(line, sizeof line, "zgps_ets2: bus_job %s[%d] = %llu", n, (int)i, (unsigned long long)v.value_u64.value);
            else snprintf(line, sizeof line, "zgps_ets2: bus_job %s[%d] (type %u)", n, (int)i, (unsigned)v.type);
            g_log(SCS_LOG_TYPE_message, line);
        }
        if (v.type == SCS_VALUE_TYPE_u32) {
            if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_bus_stages_count)) g_work.bus_stages = v.value_u32.value;
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_bus_stages_current)) current = v.value_u32.value;
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_planned_distance_km)) g_work.planned_km = v.value_u32.value;
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_stop_arrival_time_planned) && i < MAX_STAGES) g_stages[i].arrival = v.value_u32.value;
        } else if (v.type == SCS_VALUE_TYPE_u64) {
            if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_income)) g_work.income = v.value_u64.value;
        } else if (v.type == SCS_VALUE_TYPE_string && i < MAX_STAGES) {
            const char *s = v.value_string.value;
            if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_stop_type)) copy_str(g_stages[i].type, s, 32);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_stop_id)) copy_str(g_stages[i].id, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_stop_name)) copy_str(g_stages[i].name, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_source_stop_name)) copy_str(g_stages[i].src, s);
        }
    }
    if (current >= MAX_STAGES) current = MAX_STAGES - 1;
    g_work.bus_stage = current;
    copy_str(g_work.bus_stop_type, g_stages[current].type, 32);
    copy_str(g_work.bus_stop_id, g_stages[current].id);
    copy_str(g_work.bus_stop_name, g_stages[current].name);
    copy_str(g_work.dst_company, g_stages[current].name);   // l'appli affiche dst_company comme destination
    copy_str(g_work.src_city, g_stages[current].src);
    g_work.bus_arrival = g_work.delivery_time = g_stages[current].arrival;
}

static SCSAPI_VOID on_config(const scs_event_t, const void *const info_v, const scs_context_t) {
    const scs_telemetry_configuration_t *info = static_cast<const scs_telemetry_configuration_t *>(info_v);
    if (!strcmp(info->id, SCS_TELEMETRY_CONFIG_truck)) {  // réservoir du camion
        for (const scs_named_value_t *a = info->attributes; a->name; ++a)
            if (!strcmp(a->name, SCS_TELEMETRY_CONFIG_ATTRIBUTE_fuel_capacity) && a->value.type == SCS_VALUE_TYPE_float) g_work.fuel_capacity = a->value.value_float.value;
        return;
    }
    const bool any = info->attributes && info->attributes->name;
    unsigned int kind = !strcmp(info->id, SCS_TELEMETRY_CONFIG_job) ? 1u : !strcmp(info->id, SCS_TELEMETRY_CONFIG_car_job) ? 2u
                      : !strcmp(info->id, SCS_TELEMETRY_CONFIG_bus_job) ? 3u : 0u;
    if (!kind) return;
    // le jeu envoie les trois configurations ; une configuration vide ne remet a zero que la mission de son genre
    if (!any && g_work.job_kind != kind && g_work.job_kind != 0) return;
    clear_job();
    if (!any) return;
    g_work.on_job = 1; g_work.job_kind = kind;
    if (kind == 3) { on_bus_job(info); return; }
    for (const scs_named_value_t *a = info->attributes; a->name; ++a) {
        const char *n = a->name; const scs_value_t &v = a->value;
        if (v.type == SCS_VALUE_TYPE_string) {
            const char *s = v.value_string.value;
            if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_source_city)) copy_str(g_work.src_city, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_source_company)) copy_str(g_work.src_company, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_city)) copy_str(g_work.dst_city, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_company)) copy_str(g_work.dst_company, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_city_id)) copy_str(g_work.dst_city_id, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_destination_company_id)) copy_str(g_work.dst_company_id, s);
            else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_cargo)) copy_str(g_work.cargo, s);
        } else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_income) && v.type == SCS_VALUE_TYPE_u64) g_work.income = v.value_u64.value;
        else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_delivery_time) && v.type == SCS_VALUE_TYPE_u32) g_work.delivery_time = v.value_u32.value;
        else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_planned_distance_km) && v.type == SCS_VALUE_TYPE_u32) g_work.planned_km = v.value_u32.value;
        else if (!strcmp(n, SCS_TELEMETRY_CONFIG_ATTRIBUTE_cargo_mass) && v.type == SCS_VALUE_TYPE_float) g_work.cargo_mass = v.value_float.value;
    }
}

SCSAPI_RESULT scs_telemetry_init(const scs_u32_t version, const scs_telemetry_init_params_t *const params) {
    if (version != SCS_TELEMETRY_VERSION_1_01 && version != SCS_TELEMETRY_VERSION_1_00) return SCS_RESULT_unsupported;
    const scs_telemetry_init_params_v100_t *p = static_cast<const scs_telemetry_init_params_v100_t *>(params);
    if (strcmp(p->common.game_id, SCS_GAME_ID_EUT2) != 0 && strcmp(p->common.game_id, SCS_GAME_ID_ATS) != 0) return SCS_RESULT_unsupported; // ETS2 et ATS : même moteur, mêmes canaux

    g_map = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(zgps_t), L"Local\\ZGpsEts2");
    if (!g_map) return SCS_RESULT_generic_error;
    g = static_cast<zgps_t *>(MapViewOfFile(g_map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(zgps_t)));
    if (!g) { CloseHandle(g_map); g_map = nullptr; return SCS_RESULT_generic_error; }
    memset(&g_work, 0, sizeof g_work); memset(g, 0, sizeof(zgps_t));
    g_work.paused = 1; g->magic = g_work.magic = 0x3150475A; g->version = g_work.version = 4; g_log = p->common.log;
    g_work.rest_stop = g_work.mandatory_break = NO_VALUE;
    g_work.fuel = g_work.fuel_range = g_work.fuel_capacity = -1.0f;
    g_work.trailer_wear_chassis = g_work.trailer_wear_body = g_work.trailer_wear_wheels = g_work.cargo_damage = -1.0f;
    g_work.local_scale = -1.0f;

    p->register_for_event(SCS_TELEMETRY_EVENT_frame_end, on_frame_end, nullptr);
    p->register_for_event(SCS_TELEMETRY_EVENT_paused, on_pause, nullptr);
    p->register_for_event(SCS_TELEMETRY_EVENT_started, on_pause, nullptr);
    p->register_for_event(SCS_TELEMETRY_EVENT_configuration, on_config, nullptr);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_world_placement, SCS_U32_NIL, SCS_VALUE_TYPE_dplacement, SCS_TELEMETRY_CHANNEL_FLAG_none, on_placement, nullptr);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_speed, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_float, &g_work.speed);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_navigation_speed_limit, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_float, &g_work.speed_limit);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_navigation_distance, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_float, &g_work.nav_distance);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_navigation_time, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_float, &g_work.nav_time);
    p->register_for_channel(SCS_TELEMETRY_CHANNEL_local_scale, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.local_scale);
    p->register_for_channel(SCS_TELEMETRY_CHANNEL_game_time, SCS_U32_NIL, SCS_VALUE_TYPE_u32, SCS_TELEMETRY_CHANNEL_FLAG_none, on_u32, &g_work.game_time);
    p->register_for_channel(SCS_TELEMETRY_CHANNEL_next_rest_stop, SCS_U32_NIL, SCS_VALUE_TYPE_s32, SCS_TELEMETRY_CHANNEL_FLAG_none, on_s32, &g_work.rest_stop);
    p->register_for_channel(SCS_TELEMETRY_CHANNEL_next_mandatory_break, SCS_U32_NIL, SCS_VALUE_TYPE_s32, SCS_TELEMETRY_CHANNEL_FLAG_none, on_s32, &g_work.mandatory_break);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_fuel, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.fuel);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_fuel_range, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.fuel_range);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wear_engine, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.wear_engine);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wear_transmission, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.wear_transmission);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wear_cabin, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.wear_cabin);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wear_chassis, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.wear_chassis);
    p->register_for_channel(SCS_TELEMETRY_TRUCK_CHANNEL_wear_wheels, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.wear_wheels);
    // première remorque ("trailer.0.…" ; les canaux "trailer.…" sans numéro sont l'ancienne forme)
    p->register_for_channel("trailer.0.connected", SCS_U32_NIL, SCS_VALUE_TYPE_bool, SCS_TELEMETRY_CHANNEL_FLAG_none, on_bool, &g_work.trailer_connected);
    p->register_for_channel("trailer.0.wear.chassis", SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.trailer_wear_chassis);
    p->register_for_channel("trailer.0.wear.body", SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.trailer_wear_body);
    p->register_for_channel("trailer.0.wear.wheels", SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.trailer_wear_wheels);
    p->register_for_channel(SCS_TELEMETRY_JOB_CHANNEL_cargo_damage, SCS_U32_NIL, SCS_VALUE_TYPE_float, SCS_TELEMETRY_CHANNEL_FLAG_none, on_wear, &g_work.cargo_damage);
    p->common.log(SCS_LOG_TYPE_message, "zgps_ets2: telemetrie GPS Zyphro active (Local\\ZGpsEts2)");
    return SCS_RESULT_ok;
}

SCSAPI_VOID scs_telemetry_shutdown(void) {
    if (g) { UnmapViewOfFile(g); g = nullptr; }
    if (g_map) { CloseHandle(g_map); g_map = nullptr; }
}

BOOL APIENTRY DllMain(HMODULE, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_DETACH) scs_telemetry_shutdown();
    return TRUE;
}
