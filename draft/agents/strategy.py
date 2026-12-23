"""Проверяемые признаки по именам способностей снимка OpenDota."""

import json
from functools import lru_cache

from draft.agents.items import BY_ID, ITEMS, purchase_snapshot
from draft.agents.mechanics import CATALOG, DATA, HERO_EFFECTS

TRAITS = {
    "инициация": "axe_berserkers_call tidehunter_ravage legion_commander_duel enigma_black_hole",
    "оглушение": "lion_impale sven_storm_bolt tidehunter_ravage earthshaker_fissure centaur_hoof_stomp",
    "корни": "crystal_maiden_frostbite meepo_earthbind abyssal_underlord_pit_of_malice",
    "контроль": "axe_berserkers_call lion_voodoo shadow_shaman_voodoo bane_fiends_grip enigma_black_hole",
    "массовый урон": "medusa_split_shot axe_counter_helix bristleback_quill_spray juggernaut_blade_fury tidehunter_ravage pugna_nether_blast",
    "физический урон": "phantom_assassin_stifling_dagger elder_titan_earth_splitter tusk_tag_team",
    "магический урон": "ancient_apparition_chilling_touch arc_warden_spark_wraith elder_titan_earth_splitter rattletrap_battery_assault",
    "мобильность": "antimage_blink phantom_assassin_phantom_strike puck_ethereal_jaunt",
    "защита": "juggernaut_blade_fury antimage_counterspell bristleback_bristleback medusa_mana_shield",
    "лечение": "chen_hand_of_god juggernaut_healing_ward omniknight_purification",
    "спасение": "abaddon_aphotic_shield winter_wyvern_cold_embrace",
    "давление на строения": "pugna_nether_blast leshrac_diabolic_edict death_prophet_exorcism",
    "накопление бонусов к поздней игре": "legion_commander_duel lion_finger_of_death axe_culling_blade",
    "фарм золота": "alchemist_goblins_greed",
    "развеивание": "juggernaut_blade_fury",
}


@lru_cache(maxsize=256)
def profile(hero, version):
    abilities = CATALOG["heroes"][hero]
    result = {
        label: a
        for label, keys in TRAITS.items()
        for a in keys.split()
        if a in abilities
    }
    for key, label in dict(
        hold="контроль",
        heal="лечение",
        death_save="спасение",
        ally_strong_dispel="развеивание",
        area_damage="массовый урон",
    ).items():
        if key in HERO_EFFECTS[hero]:
            result[label] = HERO_EFFECTS[hero][key]
    if {"оглушение", "корни"} & result.keys():
        result.setdefault("контроль", result.get("оглушение") or result["корни"])
    return result


def team(heroes, version):
    known = {h: profile(h, version) for h in heroes}
    strong = sorted({k for p in known.values() for k in p})
    return dict(
        profiles=known,
        strengths=strong,
        gaps=sorted(
            {"контроль", "массовый урон", "спасение", "инициация"} - set(strong)
        ),
    )


for label, keys in {
    "оглушение": "chaos_knight_chaos_bolt dragon_knight_dragon_tail earth_spirit_rolling_boulder gyrocopter_homing_missile hoodwink_bushwhack lina_light_strike_array luna_lucent_beam mars_spear mirana_arrow monkey_king_boundless_strike nyx_assassin_impale ogre_magi_fireblast sandking_burrowstrike skeleton_king_hellfire_blast slardar_slithereen_crush spirit_breaker_charge_of_darkness tiny_avalanche vengefulspirit_magic_missile windrunner_shackleshot",
    "контроль": "dark_seer_vacuum disruptor_glimpse kunkka_torrent lich_sinister_gaze marci_grapple muerta_dead_shot night_stalker_crippling_fear obsidian_destroyer_astral_imprisonment rubick_telekinesis silencer_global_silence skywrath_mage_ancient_seal storm_spirit_electric_vortex warlock_upheaval drow_ranger_wave_of_silence",
    "корни": "dark_willow_bramble_maze ember_spirit_searing_chains lone_druid_entangle naga_siren_ensnare",
    "массовый урон": "batrider_firefly beastmaster_wild_axes bloodseeker_blood_bath brewmaster_thunder_clap clinkz_burning_barrage grimstroke_dark_artistry keeper_of_the_light_illuminate largo_frogstomp magnataur_shockwave nevermore_shadowraze1 primal_beast_trample queenofpain_scream_of_pain razor_plasma_field shredder_whirling_death sniper_shrapnel techies_sticky_bomb tinker_march_of_the_machines troll_warlord_whirling_axes_melee undying_decay venomancer_venomous_gale viper_nethertoxin wisp_spirits zuus_arc_lightning",
    "мобильность": "broodmother_spin_web faceless_void_time_walk furion_teleportation kez_grappling_claw morphling_waveform pangolier_swashbuckle phoenix_icarus_dive queenofpain_blink riki_blink_strike slark_pounce spectre_shadow_step void_spirit_astral_step weaver_shukuchi",
    "защита": "huskar_berserkers_blood life_stealer_rage spectre_dispersion templar_assassin_refraction ursa_enrage visage_gravekeepers_cloak",
    "лечение": "dawnbreaker_luminosity enchantress_natures_attendants treant_living_armor",
    "спасение": "shadow_demon_disruption ringmaster_the_box",
    "призыв": "lycan_summon_wolves furion_force_of_nature",
    "иллюзии": "phantom_lancer_juxtapose terrorblade_conjure_image naga_siren_mirror_image",
    "фарм золота": "doom_bringer_devour bounty_hunter_jinada",
    "регенерация": "invoker_quas",
}.items():
    TRAITS[label] = TRAITS.get(label, "") + " " + keys

# Длительность матча — наблюдаемая характеристика, причинный эффект не оцениваем.
DURATION = json.loads((DATA / "duration-7.42a.json").read_text())
TRAITS.update(
    {
        "зависимость от запаса маны": "medusa_mana_shield storm_spirit_ball_lightning obsidian_destroyer_arcane_orb",
        "иммунитет к отрицательным эффектам": "juggernaut_blade_fury life_stealer_rage",
        "отключение пассивных способностей": "viper_viper_strike",
        "сопротивление магии": "antimage_counterspell juggernaut_blade_fury life_stealer_rage oracle_fates_edict",
        "постоянное усиление за убийства": "slark_essence_shift lion_finger_of_death",
        "усиление с уровнями формы": "dragon_knight_elder_dragon_form",
    }
)


@lru_cache(maxsize=1024)
def resources(hero, role, version):
    rows = purchase_snapshot()["heroes"].get(hero, {}).get(role, {}).get("core", [])
    priced = [
        (ITEMS[BY_ID[row["id"]]]["cost"], row["count"])
        for row in rows
        if row["id"] in BY_ID and ITEMS[BY_ID[row["id"]]]["cost"]
    ]
    n = sum(count for _, count in priced)
    return dict(
        observations=n,
        mean_cost=round(sum(price * count for price, count in priced) / n)
        if n >= 30
        else None,
    )


def context_lines(hero, role, version):
    lines = []
    for label, (n, w) in zip(
        ("10–29 мин", "30–44 мин", "45+ мин"), DURATION["heroes"][hero]
    ):
        if n >= 30:
            lines.append(f"{label} {w}/{n} побед ({w / n:.0%})")
    cost = resources(hero, role, version)
    if cost["mean_cost"]:
        lines.append(
            f"Средняя цена основной покупки на {role} — {cost['mean_cost']} золота ({cost['observations']} наблюдений)"
        )
    return lines
