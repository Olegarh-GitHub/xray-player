"""Build the OLR green-suit stalker player model for Garry's Mod.

Sources (verified OLR 2.5 -> Source port artifacts):
  - reference SMD:  _olr_research/porting/build/ragdolls/actors/hero/stalker_hood/
  - OMF clips (1569, actors/stalker_animation.omf): .../hero/stalker_military/anims
  - clip metadata (frames/loop):                     .../03/4uvak/meta.json
  - ragdoll QC (PHY + joint constraints):            .../hero/stalker_hood/stalker_hood.qc
  - materials (act_stalker, act_stalker_face, act_ryukzak):
        garrysmod/addons/olr_ragdolls_auto/materials/models/act/
  - step timings:  gamedata/config/creatures/m_stalker.ltx [stalker_step_manager]
  - step sounds:   gamedata/gamemtl.xr + gamedata/sounds/material/*

Key facts verified in GMod (2026-12-21/22):
  - Raw Blender-convention SMD (-Y forward, +X left) is rendered by Source
    with +X forward / +Y left at entity angles 0 (same as Valve's kleiner.mdl),
    so the reference mesh is used as-is.
  - The OMF animation SMDs face +Y (180 degrees off the mesh); every animation
    gets its root bone (bip01_pelvis) local transform yawed by 180 degrees.
  - QC `$attachment ... rotate x y z` is QAngle (pitch, yaw, roll):
    R = Rz(z) @ Ry(x) @ Rx(y); our Euler decomposition R = Rz(c)@Ry(b)@Rx(a)
    is therefore written as (b, c, a).

Output (this addon):
  models/olr/player/stalker.mdl (+ .vvd/.vtx/.phy)
  models/olr/player/anims/lib_stalker_p1.mdl, lib_stalker_p2.mdl  (1569 raw clips)
  models/olr/player/anims/lib_player_p3.mdl (composed player sequences p<slot>_*)
  materials/models/act/act_{stalker,stalker_face,ryukzak}.*
  sound/xray_player/step/*.wav (OLR OGG -> PCM16)
  lua/xray/player/sh_sequences.lua (generated animation/step metadata)

Usage:  python tools/build_player.py [--skip-libs] [--skip-sounds]
"""
import argparse
import json
import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDON = HERE.parent
ROOT = ADDON.parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from xray_env import ADDONS, GMOD, OLR_GAMEDATA, OLR_RESEARCH, STUDIOMDL

RESEARCH = OLR_RESEARCH
RAGDOLLS = RESEARCH / 'build' / 'ragdolls'
GD = OLR_GAMEDATA
SRC_DIR = RAGDOLLS / 'actors' / 'hero' / 'stalker_hood'
SRC_ANIMS = RAGDOLLS / 'actors' / 'hero' / 'stalker_military' / 'anims'
META_ANIMS = RAGDOLLS / 'actors' / '03' / '4uvak' / 'meta.json'
BUILD = RESEARCH / 'build' / 'xray_player' / 'player_stalker'
RAGDOLL_ADDON = ADDONS / 'olr_ragdolls_auto'

MODEL_REL = 'olr/player/stalker.mdl'
LIB_RELS = [
    'olr/player/anims/lib_stalker_p1.mdl',
    'olr/player/anims/lib_stalker_p2.mdl',
]
LIB3_REL = 'olr/player/anims/lib_player_p3.mdl'
LIB_CHUNK = 1000
MATERIALS = ('act_stalker', 'act_stalker_face', 'act_ryukzak')
PELVIS = 'bip01_pelvis'
FPS = 30
ANIM_ROOT_YAW_DEG = 180.0
STEP_SOUND_SUBDIR = 'xray_player/step'


# ---------------------------------------------------------------- math
def euler_mat(rx, ry, rz):
    """R = Rz(rz) @ Ry(ry) @ Rx(rx); SMD / Blender XYZ convention."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    Rx = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    Ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    Rz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    return mat_mul(Rz, mat_mul(Ry, Rx))


def mat_euler(R):
    sy = max(-1.0, min(1.0, -R[2][0]))
    ry = math.asin(sy)
    if abs(math.cos(ry)) > 1e-6:
        rx = math.atan2(R[2][1], R[2][2])
        rz = math.atan2(R[1][0], R[0][0])
    else:
        rx = math.atan2(-R[1][2], R[1][1])
        rz = 0.0
    return rx, ry, rz


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def mat_vec(R, v):
    return [sum(R[i][k] * v[k] for k in range(3)) for i in range(3)]


def mat_t(R):
    return [[R[j][i] for j in range(3)] for i in range(3)]


def mat_v_mul(a, b):
    return [sum(a[i][k] * b[k] for k in range(3)) for i in range(3)]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def rot_z(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[c, -s, 0], [s, c, 0], [0, 0, 1]]


def rot_y(deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return [[c, 0, s], [0, 1, 0], [-s, 0, c]]



# ---------------------------------------------------------------- SMD
def parse_smd(path):
    lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    ni = lines.index('nodes')
    nodes, order = {}, []
    k = ni + 1
    while lines[k].strip() != 'end':
        m = re.match(r'\s*(\d+)\s+"([^"]+)"\s+(-?\d+)', lines[k])
        if m:
            idx, name, par = int(m.group(1)), m.group(2), int(m.group(3))
            nodes[idx] = (name, par)
            order.append(idx)
        k += 1
    sk = lines.index('skeleton')
    frames, cur = [], None
    for line in lines[sk + 1:]:
        s = line.strip()
        if s == 'end':
            break
        if s.startswith('time '):
            cur = {}
            frames.append(cur)
        elif s:
            p = s.split()
            if len(p) >= 7 and p[0].lstrip('-').isdigit():
                try:
                    cur[int(p[0])] = [float(x) for x in p[1:7]]
                except ValueError:
                    pass
    return {'lines': lines, 'nodes': nodes, 'order': order, 'frames': frames}


def fk_world(nodes, frame):
    parent = {i: p for i, (_, p) in nodes.items()}
    world = {}

    def get(i):
        if i in world:
            return world[i]
        p = frame[i]
        R = euler_mat(p[3], p[4], p[5])
        pos = p[0:3]
        par = parent.get(i, -1)
        if par < 0 or par not in frame:
            world[i] = (R, pos)
        else:
            PR, Pp = get(par)
            world[i] = (mat_mul(PR, R), [Pp[k] + mat_vec(PR, pos)[k] for k in range(3)])
        return world[i]

    for i in frame:
        get(i)
    return world


def rotate_frame_root(frame, root, yaw_deg):
    Rz = rot_z(yaw_deg)
    p = frame[root]
    out = dict(frame)
    pos = mat_vec(Rz, p[0:3])
    R = mat_mul(Rz, euler_mat(p[3], p[4], p[5]))
    ex, ey, ez = mat_euler(R)
    out[root] = [pos[0], pos[1], pos[2], ex, ey, ez]
    return out


def root_index(nodes):
    for i, (nm, par) in nodes.items():
        if nm == PELVIS and par < 0:
            return i
    raise RuntimeError('no root pelvis bone')


def write_anim_smd(dst, nodes, order, frames, fix_yaw=True):
    root = root_index(nodes) if fix_yaw else None
    out = ['version 1', 'nodes']
    for idx in order:
        nm, par = nodes[idx]
        out.append(f'{idx} "{nm}" {par}')
    out += ['end', 'skeleton']
    for fi, frame in enumerate(frames):
        out.append(f'time {fi}')
        f = rotate_frame_root(frame, root, ANIM_ROOT_YAW_DEG) if fix_yaw else frame
        for idx in order:
            if idx in f:
                vals = f[idx]
                out.append(f'{idx} ' + ' '.join(f'{v:.6f}' for v in vals))
            else:
                out.append(f'{idx} 0.000000 0.000000 0.000000 0.000000 0.000000 0.000000')
    out += ['end', '']
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text('\n'.join(out), encoding='ascii')


def load_clip(name, rotate_root=True):
    smd = parse_smd(SRC_ANIMS / (name + '.smd'))
    if rotate_root:
        root = root_index(smd['nodes'])
        smd['frames'] = [rotate_frame_root(f, root, ANIM_ROOT_YAW_DEG) for f in smd['frames']]
    return smd


def sample_frame(frames, t, cyclic):
    n = len(frames)
    if n == 1:
        return frames[0]
    if cyclic:
        t = t % n
    else:
        t = max(0.0, min(n - 1, t))
    i0 = int(math.floor(t))
    frac = t - i0
    if cyclic:
        i1 = (i0 + 1) % n
    else:
        i1 = min(n - 1, i0 + 1)
    if frac < 1e-6 or i0 == i1:
        return frames[i0]
    f0, f1 = frames[i0], frames[i1]
    out = {}
    for idx, v in f0.items():
        w = f1.get(idx, v)
        out[idx] = [v[k] * (1 - frac) + w[k] * frac for k in range(6)]
    return out


def compose_clips(legs, torso, upper, action=False):
    lf, tf = legs['frames'], torso['frames']
    nodes, order = legs['nodes'], legs['order']
    out = []
    if action:
        n = len(tf)
        for i in range(n):
            leg_frame = lf[i % len(lf)]
            tor_frame = tf[i]
            out.append({idx: (tor_frame[idx] if idx in upper and idx in tor_frame
                              else leg_frame[idx])
                        for idx in order})
    else:
        n = len(lf)
        for i in range(n):
            leg_frame = lf[i]
            tor_frame = sample_frame(tf, i * len(tf) / n, cyclic=True)
            out.append({idx: (tor_frame[idx] if idx in upper and idx in tor_frame
                              else leg_frame[idx])
                        for idx in order})
    return {'nodes': nodes, 'order': order, 'frames': out}


def compute_upper_bones(smd):
    """Everything above the pelvis/spine split minus legs, tail and implicit."""
    nodes = smd['nodes']
    excluded = {PELVIS, 'bip01_l_thigh', 'bip01_l_calf', 'bip01_l_foot',
                'bip01_l_toe0', 'bip01_r_thigh', 'bip01_r_calf',
                'bip01_r_foot', 'bip01_r_toe0', 'bip01_tail', 'blender_implicit'}
    return {i for i, (nm, _) in nodes.items() if nm not in excluded}


# ---------------------------------------------------------------- attachments
def compute_attachments():
    # eyes: rest pose of the reference mesh; world-aligned in game at entity angles 0
    ref = parse_smd(SRC_DIR / 'stalker_hood_ref.smd')
    world = fk_world(ref['nodes'], ref['frames'][0])
    nm = {n: i for i, (n, _) in ref['nodes'].items()}
    R_head, p_head = world[nm['bip01_head']]
    eye_mid = [(world[nm['eye_left']][1][k] + world[nm['eye_right']][1][k]) * 0.5
               for k in range(3)]
    R_target_raw = rot_z(-90.0)  # game identity at entity angles 0 -> raw Rz(-90)
    eyes_local = mat_vec(mat_t(R_head), [eye_mid[k] - p_head[k] for k in range(3)])
    R_eyes = mat_mul(mat_t(R_head), R_target_raw)

    # hands: muzzle direction D = R_hand -> L_finger1 in the rifle aiming pose.
    # The weapon raw frame is (+X muzzle, +Y left, +Z up); build an upright
    # character-aligned frame (D, up x D, up) and store it relative to each
    # hand bone. SWEP worldmodel angles {0,-90,0} then align raw +X (muzzle)
    # with the player's forward at entity angles 0, independent of hand roll.
    aim = load_clip('norm_torso_2_aim_1')
    aw = fk_world(aim['nodes'], aim['frames'][0])
    anm = {n: i for i, (n, _) in aim['nodes'].items()}
    R_rh, p_rh = aw[anm['bip01_r_hand']]
    p_lf = aw[anm['bip01_l_finger1']][1]
    D = norm([p_lf[k] - p_rh[k] for k in range(3)])
    up = [0.0, 0.0, 1.0]
    udot = sum(up[k] * D[k] for k in range(3))
    upo = norm([up[k] - D[k] * udot for k in range(3)])
    left = norm(cross(upo, D))
    W = [[D[r], left[r], upo[r]] for r in range(3)]  # columns +X, +Y, +Z
    R_rh_local = mat_mul(mat_t(R_rh), W)
    R_lh, p_lh = aw[anm['bip01_l_hand']]
    R_lh_local = mat_mul(mat_t(R_lh), W)

    # xray_weapons' AK-74 keeps its original Config.worldmodel.offset
    # {right=-0.026, up=-0.172, forward=0} metres and adds it in the
    # attachment's angle axes (Forward=X, Right=-Y, Up=Z). Cancel it in the
    # attachment position (local_pos = -R_local * q) so the held weapon origin
    # lands at the right hand without touching xray_weapons. If that Config
    # offset changes, update WM_OFFSET_R/U/F below.
    WM_OFFSET_R, WM_OFFSET_U, WM_OFFSET_F = -0.026, -0.172, 0.0
    UPM = 39.37
    q = [WM_OFFSET_F * UPM, -WM_OFFSET_R * UPM, WM_OFFSET_U * UPM]
    rh_pos_local = mat_vec(R_rh_local, [-q[0], -q[1], -q[2]])

    atts = {
        'eyes': {'bone': 'bip01_head', 'pos': eyes_local, 'euler': mat_euler(R_eyes)},
        'anim_attachment_RH': {'bone': 'bip01_r_hand', 'pos': rh_pos_local,
                               'euler': mat_euler(R_rh_local)},
        'anim_attachment_LH': {'bone': 'bip01_l_hand', 'pos': [0.0, 0.0, 0.0],
                               'euler': mat_euler(R_lh_local)},
    }
    return atts


# ---------------------------------------------------------------- compiler helpers
def compile_qc(qc_path, bdir):
    logf = bdir / (qc_path.stem + '.log')
    with open(logf, 'w', encoding='utf-8') as f:
        r = subprocess.run([str(STUDIOMDL), '-game', str(GMOD), '-nop4', str(qc_path)],
                           stdout=f, stderr=subprocess.STDOUT, text=True)
    text = logf.read_text(encoding='utf-8', errors='replace')
    bad = [ln for ln in text.splitlines() if ln.startswith(('ERROR', 'Error'))]
    if r.returncode != 0 or bad:
        tail = '\n'.join(text.splitlines()[-25:])
        raise RuntimeError('studiomdl failed: ' + (bad[0] if bad else f'rc={r.returncode}') + '\n' + tail)
    return text


def copy_compiled(model_rel, addon_src):
    src_dir = GMOD / 'models' / Path(model_rel).parent
    dst_dir = addon_src / 'models' / Path(model_rel).parent
    dst_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(model_rel).stem
    copied = []
    exts = ('.mdl', '.vvd', '.vtx', '.dx80.vtx', '.dx90.vtx', '.phy')
    for p in sorted(src_dir.glob(stem + '.*')):
        if p.name.endswith(exts):
            shutil.copy2(p, dst_dir / p.name)
            copied.append(p.name)
            p.unlink()
    if not copied:
        raise RuntimeError(f'studiomdl produced nothing for {model_rel}')
    return copied


def read_mdl_info(mdl_path):
    d = mdl_path.read_bytes()
    bones = []
    count, off = struct.unpack_from('<2i', d, 156)
    for i in range(count):
        o = off + i * 216
        no, par = struct.unpack_from('<2i', d, o)
        e = d.index(b'\0', o + no)
        bones.append((d[o + no:e].decode('ascii', 'replace'), par))
    nseq = struct.unpack_from('<i', d, 188)[0]
    natt, att_off = struct.unpack_from('<2i', d, 240)
    atts = []
    # v48 studiomdl: mstudioattachment_t is 92 bytes (stride verified)
    for i in range(natt):
        o = att_off + i * 92
        no = struct.unpack_from('<i', d, o)[0]
        e = d.index(b'\0', o + no)
        atts.append(d[o + no:e].decode('ascii', 'replace'))
    return {'bones': bones, 'num_seqs': nseq, 'attachments': atts, 'mdl_bytes': len(d)}


# ---------------------------------------------------------------- raw libs
def write_lib_qc(qc_path, lib_rel, ref_name, chunk, idle_name, file_prefix='anims/'):
    lines = [
        f'$modelname "{lib_rel}"',
        f'$model "base" "{ref_name}"',
        '$cdmaterials "models/"',
        f'$sequence "{idle_name}" "{ref_name}" fps {FPS} loop',
    ]
    for a in chunk:
        loop = ' loop' if a.get('loop') else ''
        lines.append(f'$sequence "{a["name"]}" "{file_prefix}{a["name"]}.smd" fps {FPS}{loop}')
    lines.append('')
    qc_path.write_text('\n'.join(lines), encoding='utf-8')


def build_raw_anims(anims):
    """Copy all 1569 OMF clips with the 180 deg root fix into BUILD/anims."""
    out_dir = BUILD / 'anims'
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, a in enumerate(anims, 1):
        dst = out_dir / (a['name'] + '.smd')
        src = SRC_ANIMS / (a['name'] + '.smd')
        if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime:
            continue
        smd = parse_smd(src)
        write_anim_smd(dst, smd['nodes'], smd['order'], smd['frames'], fix_yaw=True)
        if i % 300 == 0:
            print(f'  raw anims {i}/{len(anims)}')


def build_libs(anims, addon_src, skip):
    libs = []
    chunks = [anims[i:i + LIB_CHUNK] for i in range(0, len(anims), LIB_CHUNK)]
    for ci, chunk in enumerate(chunks):
        lib_rel = LIB_RELS[ci]
        if skip and (addon_src / 'models' / lib_rel).is_file():
            libs.append(lib_rel)
            print(f'  lib reuse {lib_rel}')
            continue
        idle_name = 'lib_idle_' + Path(lib_rel).stem
        qc = BUILD / (Path(lib_rel).stem + '.qc')
        write_lib_qc(qc, lib_rel, 'stalker_ref.smd', chunk, idle_name)
        print(f'  compile lib {lib_rel}: {len(chunk)} clips ...')
        compile_qc(qc, BUILD)
        copy_compiled(lib_rel, addon_src)
        libs.append(lib_rel)
    return libs


# ---------------------------------------------------------------- composed sequences
SLOTS = [0, 1, 2, 7]
SLOT_FALLBACK = {3: 2, 4: 2, 5: 2, 6: 2, 8: 2, 9: 2, 10: 2, 11: 2, 12: 2, 13: 2}

# suffix, legs clip, movement axis in raw model space (after root fix), loop
LEGS_STATES = [
    ('idle', 'norm_idle_0', None, True),
    ('walk_fwd', 'norm_walk_fwd_0', (0, -1, 0), True),
    ('walk_back', 'norm_walk_back_0', (0, 1, 0), True),
    ('walk_ls', 'norm_walk_ls_0', (1, 0, 0), True),
    ('walk_rs', 'norm_walk_rs_0', (-1, 0, 0), True),
    ('run_fwd', 'norm_run_fwd_0', (0, -1, 0), True),
    ('run_back', 'norm_run_back_0', (0, 1, 0), True),
    ('run_ls', 'norm_run_ls_0', (1, 0, 0), True),
    ('run_rs', 'norm_run_rs_0', (-1, 0, 0), True),
    ('run_fwd_ls', 'norm_run_fwd_ls_0', (0.7071, -0.7071, 0), True),
    ('run_fwd_rs', 'norm_run_fwd_rs_0', (-0.7071, -0.7071, 0), True),
    ('run_back_ls', 'norm_run_back_ls_0', (0.7071, 0.7071, 0), True),
    ('run_back_rs', 'norm_run_back_rs_0', (-0.7071, 0.7071, 0), True),
    ('sprint_fwd', 'norm_escape_00', (0, -1, 0), True),
    ('sprint_ls', 'norm_escape_ls_00', (1, 0, 0), True),
    ('sprint_rs', 'norm_escape_rs_00', (-1, 0, 0), True),
    ('jump_begin', 'norm_jump_begin', None, False),
    ('jump_idle', 'norm_jump_idle', None, True),
    ('jump_end', 'norm_jump_end', None, False),
    ('jump_end1', 'norm_jump_end_1', None, False),
    ('cidle', 'cr_idle_0', None, True),
    ('cwalk_fwd', 'cr_walk_fwd_0', (0, -1, 0), True),
    ('cwalk_back', 'cr_walk_back_0', (0, 1, 0), True),
    ('cwalk_ls', 'cr_walk_ls_0', (1, 0, 0), True),
    ('cwalk_rs', 'cr_walk_rs_0', (-1, 0, 0), True),
    ('crun_fwd', 'cr_run_fwd_0', (0, -1, 0), True),
    ('crun_back', 'cr_run_back_0', (0, 1, 0), True),
    ('crun_ls', 'cr_run_ls_0', (1, 0, 0), True),
    ('crun_rs', 'cr_run_rs_0', (-1, 0, 0), True),
    ('cjump_begin', 'cr_jump_begin', None, False),
    ('cjump_idle', 'cr_jump_idle', None, True),
    ('cjump_end', 'cr_jump_end', None, False),
]
ACTION_CLIPS = ['attack_1', 'attack_0', 'attack_2', 'reload_0', 'reload_1', 'reload_2',
                'draw_0', 'holster_0', 'drop_0']
# Upper-body actions otherwise reuse idle legs, so walking stops while
# reloading or shooting. Only locomotion states are combined; idle actions
# already exist.
ACTION_MOVING_STATES = [
    'walk_fwd', 'walk_back', 'walk_ls', 'walk_rs',
    'run_fwd', 'run_back', 'run_ls', 'run_rs',
    'run_fwd_ls', 'run_fwd_rs', 'run_back_ls', 'run_back_rs',
    'sprint_fwd', 'sprint_ls', 'sprint_rs',
    'cwalk_fwd', 'cwalk_back', 'cwalk_ls', 'cwalk_rs',
    'crun_fwd', 'crun_back', 'crun_ls', 'crun_rs',
]
ACTION_NAMES = {
    'attack_1': 'attack', 'attack_0': 'attack_zoom', 'attack_2': 'attack_end',
    'reload_0': 'reload', 'reload_1': 'reload1', 'reload_2': 'reload2',
    'draw_0': 'draw', 'holster_0': 'holster', 'drop_0': 'drop',
}


def exists_clip(name):
    return (SRC_ANIMS / (name + '.smd')).is_file()


def pick_clip(*names):
    for n in names:
        if n and exists_clip(n):
            return n
    return None


def torso_for_state(slot, state):
    if state == 'aim' or state == 'caim':
        prefix = 'cr_torso' if state == 'caim' else 'norm_torso'
        return pick_clip(f'{prefix}_{slot}_aim_0', f'{prefix}_0_aim_0')
    if state == 'cidle':
        return pick_clip(f'cr_torso_{slot}_aim_1', 'cr_torso_0_aim_1')
    if state.startswith('cwalk'):
        return pick_clip(f'cr_torso_{slot}_aim_2', f'cr_torso_{slot}_aim_1', 'cr_torso_0_aim_1')
    if state.startswith('crun'):
        return pick_clip(f'cr_torso_{slot}_aim_3', f'cr_torso_{slot}_aim_1', 'cr_torso_0_aim_1')
    if state.startswith('cjump'):
        return pick_clip(f'cr_torso_{slot}_aim_1', 'cr_torso_0_aim_1')
    if state == 'idle':
        if slot == 0:
            return pick_clip('norm_torso_0_aim_0', 'norm_torso_0_aim_2')
        return pick_clip(f'norm_torso_{slot}_aim_1', f'norm_torso_{slot}_aim_0',
                         'norm_torso_0_aim_0')
    if state.startswith('walk'):
        return pick_clip(f'norm_torso_{slot}_aim_2', f'norm_torso_{slot}_aim_1',
                         'norm_torso_0_aim_2')
    if state.startswith('run'):
        return pick_clip(f'norm_torso_{slot}_aim_3', f'norm_torso_{slot}_aim_2',
                         'norm_torso_0_aim_3')
    if state.startswith('sprint'):
        return pick_clip(f'norm_torso_{slot}_escape_0', f'norm_torso_{slot}_aim_3',
                         'norm_torso_0_escape_0')
    if state.startswith('jump'):
        return pick_clip(f'norm_torso_{slot}_aim_1', f'norm_torso_{slot}_aim_0',
                         'norm_torso_0_aim_0')
    return None


def compute_stride(legs_smd, axis):
    """Rough ground distance covered by one full cycle (Source units)."""
    if axis is None:
        return 0.0
    nodes = legs_smd['nodes']
    nm = {n: i for i, (n, _) in nodes.items()}
    ax = norm(axis)
    ranges = []
    for foot in ('bip01_l_foot', 'bip01_r_foot'):
        vals = []
        for frame in legs_smd['frames']:
            w = fk_world(nodes, frame)
            pv = w[nm[PELVIS]][1]
            fp = w[nm[foot]][1]
            vals.append(sum((fp[k] - pv[k]) * ax[k] for k in range(3)))
        ranges.append(max(vals) - min(vals))
    stride = 2.0 * (sum(ranges) / len(ranges))
    return round(stride, 2)


def build_composed_anims():
    anim_dir = BUILD / 'player_anims'
    anim_dir.mkdir(parents=True, exist_ok=True)
    cache = {}

    def clip(name):
        if name not in cache:
            cache[name] = load_clip(name)
        return cache[name]

    upper = compute_upper_bones(clip('norm_walk_fwd_0'))
    library = []  # (seq_name, loop, meta dict)
    print(f'upper-body bones: {len(upper)} of {len(clip("norm_idle_0")["nodes"])}')

    def emit(seq_name, data, loop, meta):
        write_anim_smd(anim_dir / (seq_name + '.smd'), data['nodes'], data['order'],
                       data['frames'], fix_yaw=False)
        meta = dict(meta)
        meta.update({'frames': len(data['frames']), 'loop': loop})
        library.append((seq_name, loop, meta))

    legs_meta = {s: (clip_name, axis, loop) for s, clip_name, axis, loop in LEGS_STATES}
    legs_data = {s: clip(clip_name) for s, clip_name, _, _ in LEGS_STATES}

    for slot in SLOTS:
        for suffix, legs_clip, axis, loop in LEGS_STATES:
            torso_clip = torso_for_state(slot, suffix)
            seq_name = f'p{slot}_{suffix}'
            if torso_clip:
                data = compose_clips(legs_data[suffix], clip(torso_clip), upper)
            else:
                data = compose_clips(legs_data[suffix], legs_data[suffix], upper)
            stride = compute_stride(legs_data[suffix], axis)
            emit(seq_name, data, loop, {
                'legs': legs_clip, 'torso': torso_clip or '', 'stride': stride, 'speed': 1.0,
            })
        # aim pose (hip idle legs + zoom torso)
        aim_torso = pick_clip(f'norm_torso_{slot}_aim_0', f'cr_torso_{slot}_aim_0')
        if aim_torso:
            data = compose_clips(legs_data['idle'], clip(aim_torso), upper)
            emit(f'p{slot}_aim', data, True, {'legs': 'norm_idle_0', 'torso': aim_torso,
                                               'stride': 0.0, 'speed': 1.0})
        caim_torso = pick_clip(f'cr_torso_{slot}_aim_0')
        if caim_torso:
            data = compose_clips(legs_data['cidle'], clip(caim_torso), upper)
            emit(f'p{slot}_caim', data, True, {'legs': 'cr_idle_0', 'torso': caim_torso,
                                               'stride': 0.0, 'speed': 1.0})
        # upper-body actions over standing / crouching idle legs
        for suffix in ACTION_CLIPS:
            tclip = pick_clip(f'norm_torso_{slot}_{suffix}')
            if not tclip:
                continue
            aname = ACTION_NAMES[suffix]
            tsmd = clip(tclip)
            for cflag, leg_name, leg_clip, pfx in ((False, 'norm_idle_0', 'norm_idle_0', ''),
                                                     (True, 'cr_idle_0', 'cr_idle_0', '_c')):
                data = compose_clips(clip(leg_clip), tsmd, upper, action=True)
                speed = 2.0 if suffix.startswith('attack') else (1.7 if suffix.startswith('reload') else 1.0)
                meta = {'legs': leg_name, 'torso': tclip, 'stride': 0.0, 'speed': speed}
                if cflag:
                    meta['crouch'] = True
                emit(f'p{slot}_{aname}{pfx}', data, False, meta)
        # Action + locomotion variants keep legs moving while the torso
        # reloads or fires; idle versions already exist above.
        for action_suffix, action_name, action_speed in (
                ('reload_0', 'reload', 1.7),
                ('attack_1', 'attack', 2.0),
                ('attack_0', 'attack_zoom', 2.0)):
            action_torso = pick_clip(f'norm_torso_{slot}_{action_suffix}')
            if not action_torso:
                continue
            action_smd = clip(action_torso)
            for suffix in ACTION_MOVING_STATES:
                legs_item = next((x for x in LEGS_STATES if x[0] == suffix), None)
                if not legs_item:
                    continue
                _, legs_clip, _, _ = legs_item
                data = compose_clips(legs_data[suffix], action_smd, upper, action=True)
                emit(f'p{slot}_{action_name}_{suffix}', data, False, {
                    'legs': legs_clip, 'torso': action_torso, 'stride': 0.0,
                    'speed': action_speed,
                })

    # death clips (full poses, raw clips with the root fix already applied)
    for seq_name, src_name in (('p_death', 'norm_death_0'), ('p_death_crouch', 'cr_death_0')):
        smd = clip(src_name)
        write_anim_smd(anim_dir / (seq_name + '.smd'), smd['nodes'], smd['order'],
                       smd['frames'], fix_yaw=False)
        library.append((seq_name, False, {'frames': len(smd['frames']), 'loop': False,
                                          'legs': src_name, 'torso': '', 'stride': 0.0,
                                          'speed': 1.0}))

    # compile p3 library
    qc = BUILD / 'lib_player_p3.qc'
    lines = [
        f'$modelname "{LIB3_REL}"',
        '$model "base" "stalker_ref.smd"',
        '$cdmaterials "models/"',
        f'$sequence "lib_idle_lib_player_p3" "stalker_ref.smd" fps {FPS} loop',
    ]
    for name, loop, meta in library:
        loop_s = ' loop' if loop else ''
        lines.append(f'$sequence "{name}" "player_anims/{name}.smd" fps {FPS}{loop_s}')
    lines.append('')
    qc.write_text('\n'.join(lines), encoding='utf-8')
    print(f'compile composed lib {LIB3_REL}: {len(library)} sequences ...')
    compile_qc(qc, BUILD)
    copy_compiled(LIB3_REL, ADDON)
    return [(name, meta) for name, loop, meta in library]


# ---------------------------------------------------------------- steps & sounds
def parse_step_config(path):
    text = path.read_text(encoding='cp1251', errors='replace')
    m = re.search(r'\[stalker_step_manager\](.*?)(\n\[|\Z)', text, re.S)
    if not m:
        return {}
    rows = {}
    for line in m.group(1).splitlines():
        line = line.split(';')[0].strip()
        if '=' not in line:
            continue
        k, v = [x.strip() for x in line.split('=', 1)]
        try:
            vals = [float(x.strip()) for x in v.split(',')]
        except ValueError:
            continue
        if len(vals) >= 5:
            rows[k] = {'cycles': int(vals[0]),
                       'steps': [[round(vals[1], 4), round(vals[2], 4)],
                                 [round(vals[3], 4), round(vals[4], 4)]]}
    return rows


def parse_gamemtl_actor_steps(path):
    d = path.read_bytes()

    def chunks(start, end):
        off = start
        while off + 8 <= end:
            cid, size = struct.unpack_from('<II', d, off)
            yield cid, off + 8, size
            off += 8 + size

    def sub(start, size, want):
        for cid, p, s in chunks(start, start + size):
            if cid == want:
                return p, s
        return None

    def rstr(p):
        e = d.index(b'\0', p)
        return d[p:e].decode('latin1')

    top = {cid: (p, s) for cid, p, s in chunks(0, len(d))}
    mats = {}
    p, s = top[0x1002]
    for cid, cp, cs in chunks(p, p + s):
        m = sub(cp, cs, 0x1000)
        if not m:
            continue
        mid = struct.unpack_from('<I', d, m[0])[0]
        mats[mid] = rstr(m[0] + 4)
    actor_id = next(i for i, n in mats.items() if n.lower() == 'creatures\\actor')
    pairs = {}
    p, s = top[0x1003]
    for cid, cp, cs in chunks(p, p + s):
        pm = sub(cp, cs, 0x1000)
        ps_ = sub(cp, cs, 0x1003)
        if not pm or not ps_:
            continue
        m0, m1, pid, parent = struct.unpack_from('<4I', d, pm[0])
        if m0 != actor_id and m1 != actor_id:
            continue
        other = m1 if m0 == actor_id else m0
        sounds = [x for x in rstr(ps_[0]).split(',') if x.strip()]
        pairs[mats.get(other, str(other))] = sounds
    return pairs


def short_material(name):
    n = name
    for prefix in ('materials\\', 'creatures\\', 'objects\\'):
        if n.startswith(prefix):
            n = n[len(prefix):]
    return re.sub(r'[^a-z0-9_]+', '_', n.lower())


def build_step_sounds(pairs, skip_sounds=False):
    """Convert the OLR actor step OGG sets to WAV and build the Lua tables."""
    dst_dir = ADDON / 'sound' / STEP_SOUND_SUBDIR
    dst_dir.mkdir(parents=True, exist_ok=True)
    sound_cache = {}
    sets, mat_to_set = {}, {}
    set_by_tuple = {}

    def wav_for(olr_path):
        rel = olr_path.replace('\\', '/')
        src = GD / 'sounds' / (rel + '.ogg')
        if not src.is_file():
            return None
        if rel in sound_cache:
            return sound_cache[rel]
        wav_name = re.sub(r'[^A-Za-z0-9_]+', '_', Path(rel).name) + '.wav'
        dst = dst_dir / wav_name
        if not skip_sounds and (not dst.is_file() or dst.stat().st_mtime < src.stat().st_mtime):
            import soundfile as sf
            data, sr = sf.read(str(src), dtype='int16')
            sf.write(str(dst), data, sr, subtype='PCM_16')
        sound_cache[rel] = f'{STEP_SOUND_SUBDIR}/{wav_name}'
        return sound_cache[rel]

    for mat, sounds in sorted(pairs.items()):
        wavs = []
        for s in sounds:
            w = wav_for(s.strip())
            if w:
                wavs.append(w)
        if not wavs:
            continue
        key = tuple(wavs)
        if key not in set_by_tuple:
            set_name = short_material(mat)
            while set_name in sets:
                set_name += '_'
            sets[set_name] = wavs
            set_by_tuple[key] = set_name
        mat_to_set[short_material(mat)] = set_by_tuple[key]
    # Alias a canonical 'default' set (do not overwrite the material mapping:
    # OLR pair 'default' shares its sound list with materials\concrete etc.).
    if 'default' not in sets and sets:
        base = mat_to_set.get('default') or next(iter(sets))
        sets['default'] = sets[base]
        mat_to_set.setdefault('default', base)
    return sets, mat_to_set


# Source surfaceprop -> OLR material short name (staleness is fine, default fallback).
SURFACE_MAP = {
    'concrete': 'concrete', 'brick': 'bricks', 'tile': 'flooring_tile',
    'plaster': 'stucco', 'metal': 'metal', 'metalplate': 'metal_plate',
    'metalgrate': 'metal_pipe', 'grate': 'metal_pipe', 'wood': 'wood',
    'wood_crate': 'wood', 'wood_plank': 'wood', 'wood_panel': 'wood',
    'wood_solid': 'tree_trunk', 'dirt': 'earth', 'grass': 'grass',
    'gravel': 'gravel', 'sand': 'sand', 'rock': 'gravel', 'stone': 'concrete',
    'water': 'water', 'slosh': 'water', 'wade': 'water', 'mud': 'dirt',
    'snow': 'earth', 'carpet': 'cloth', 'linoleum': 'flooring_tile',
    'rubber': 'default', 'plastic': 'default', 'glass': 'glass',
    'flesh': 'default', 'bloodyflesh': 'default', 'alienflesh': 'default',
    'armorflesh': 'default', 'zombieflesh': 'default', 'foliage': 'grass',
    'cloth': 'cloth', 'cardboard': 'wood', 'paper': 'default',
    'asphalt': 'asphalt', 'titanium': 'metal', 'copper': 'metal',
}


# ---------------------------------------------------------------- Lua data
def write_lua_data(clips, step_rows, sets, mat_to_set):
    lines = [
        '-- Generated by tools/build_player.py. Do not edit by hand.',
        '-- Player sequences (p<slot>_<state>, composed from OLR stalker_animation.omf)',
        '-- and OLR [stalker_step_manager] / gamemtl.xr footstep metadata.',
        'XRAY_PLAYER_ANIMS = XRAY_PLAYER_ANIMS or {}',
        'local A = XRAY_PLAYER_ANIMS',
        f'A.fps = {FPS}',
        'A.clips = {',
    ]
    used_legs = set()
    for name, meta in clips:
        loop = 'true' if meta.get('loop') else 'false'
        lines.append(
            f'    ["{name}"] = {{ frames = {meta["frames"]}, loop = {loop}, '
            f'stride = {meta.get("stride", 0.0)}, speed = {meta.get("speed", 1.0)}, '
            f'legs = "{meta.get("legs", "")}", torso = "{meta.get("torso", "")}" }},')
        used_legs.add(meta.get('legs', ''))
    lines += ['}', 'A.steps = {']
    for clip_name in sorted(step_rows):
        if clip_name not in used_legs:
            continue
        r = step_rows[clip_name]
        s = r['steps']
        lines.append(
            f'    ["{clip_name}"] = {{ cycles = {r["cycles"]}, '
            f'{{ {s[0][0]}, {s[0][1]} }}, {{ {s[1][0]}, {s[1][1]} }} }},')
    lines += ['}', 'A.stepSets = {']
    for set_name, wavs in sorted(sets.items()):
        items = ', '.join(f'"{w}"' for w in wavs)
        lines.append(f'    {set_name} = {{ {items} }},')
    lines += ['}', 'A.materialSet = {']
    for mat, set_name in sorted(mat_to_set.items()):
        lines.append(f'    ["{mat}"] = "{set_name}",')
    lines += ['}', 'A.surfaceMap = {']
    for prop, mat in sorted(SURFACE_MAP.items()):
        lines.append(f'    {prop} = "{mat}",')
    lines += [
        '}',
        '-- GMod weapon class -> OLR CHudItem::animation_slot (torso index).',
        'A.slotByClass = {',
        '    weapon_pistol = 1, weapon_357 = 1, weapon_glock = 1, weapon_usp = 1,',
        '    weapon_smg1 = 2, weapon_mp5 = 2, weapon_ar2 = 2, weapon_ak47 = 2,',
        '    weapon_m4a1 = 2, weapon_rifle = 2, weapon_sg552 = 2, weapon_aug = 2,',
        '    weapon_shotgun = 3, weapon_xm1014 = 3, weapon_crossbow = 4,',
        '    weapon_rpg = 5, weapon_crowbar = 6, weapon_stunstick = 6,',
        '    weapon_frag = 7, weapon_slam = 7, weapon_f1 = 7,',
        '    gmod_tool = 0, gmod_camera = 0, weapon_physgun = 0,',
        '    weapon_physcannon = 0, weapon_gravitygun = 0,',
        '}',
        'A.slotFallback = {',
    ]
    for k, v in sorted(SLOT_FALLBACK.items()):
        lines.append(f'    [{k}] = {v},')
    lines += [
        '}',
        '-- Surfaceprop -> OLR material short name -> step set (via materialSet).',
        'function A.SetForSurface(surfaceprop)',
        '    local mat = A.surfaceMap[surfaceprop or ""] or surfaceprop',
        '    local set = A.materialSet[mat] or A.materialSet.default',
        '    return set and A.stepSets[set] or nil',
        'end',
        '',
    ]
    dst = ADDON / 'lua' / 'xray' / 'player' / 'sh_sequences.lua'
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text('\n'.join(lines), encoding='utf-8')
    return dst


# ---------------------------------------------------------------- QC
def extract_collision_block():
    qc = (SRC_DIR / 'stalker_hood.qc').read_text(encoding='utf-8')
    idx = qc.index('$collisionjoints')
    block = qc[idx:]
    end = block.index('}')
    return block[:end + 1].replace('stalker_hood_phy.smd', 'stalker_phy.smd')


def model_qc(atts, libs):
    lines = [
        f'$modelname "{MODEL_REL}"',
        '$model "stalker" "stalker_ref.smd"',
        '$cdmaterials "models/"',
        '$surfaceprop "flesh"',
    ]
    for lib in libs:
        lines.append(f'$includemodel "{lib}"')
    lines += [
        '',
        f'$sequence "ref_idle" "stalker_ref.smd" fps {FPS} loop',
        '',
    ]
    for name in ('eyes', 'anim_attachment_RH', 'anim_attachment_LH'):
        a = atts[name]
        x, y, z = a['pos']
        rx, ry, rz = a['euler']
        # QC rotate is QAngle(pitch, yaw, roll): R = Rz(roll) @ Ry(pitch) @ Rx(yaw)
        # Our decomposition is R = Rz(rz) @ Ry(ry) @ Rx(rx) -> (pitch, yaw, roll) = (ry, rz, rx)
        lines.append(
            f'$attachment "{name}" "{a["bone"]}" {x:.4f} {y:.4f} {z:.4f} rotate '
            f'{math.degrees(ry):.4f} {math.degrees(rz):.4f} {math.degrees(rx):.4f}')
    lines.append('')
    lines.append(extract_collision_block())
    lines.append('')
    return '\n'.join(lines)


def copy_materials(addon_src):
    dst = addon_src / 'materials' / 'models' / 'act'
    dst.mkdir(parents=True, exist_ok=True)
    copied = []
    for mat in MATERIALS:
        for suffix in ('.vmt', '.vtf', '_bump.vtf'):
            src = RAGDOLL_ADDON / 'materials' / 'models' / 'act' / (mat + suffix)
            if src.is_file():
                shutil.copy2(src, dst / src.name)
                copied.append(src.name)
            elif suffix != '_bump.vtf':
                raise RuntimeError(f'missing material source {src}')
    return copied


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--skip-libs', action='store_true',
                    help='reuse compiled animation libraries when present')
    ap.add_argument('--skip-sounds', action='store_true', help='skip OGG -> WAV conversion')
    args = ap.parse_args()

    BUILD.mkdir(parents=True, exist_ok=True)
    meta = json.loads((SRC_DIR / 'meta.json').read_text(encoding='utf-8'))
    anim_meta = json.loads(META_ANIMS.read_text(encoding='utf-8'))
    anims = anim_meta['anims']
    if len(anims) != 1569:
        raise RuntimeError(f'unexpected clip count {len(anims)}')
    print(f'source {meta["src"]}: bones={meta["bones"]} materials={meta["materials"]} clips={len(anims)}')

    # 1. reference SMD (used as-is; Source renders -Y forward SMD as +X forward)
    shutil.copy2(SRC_DIR / 'stalker_hood_ref.smd', BUILD / 'stalker_ref.smd')
    shutil.copy2(SRC_DIR / 'stalker_hood_phy.smd', BUILD / 'stalker_phy.smd')
    atts = compute_attachments()
    print('attachments (bone-local QC pitch/yaw/roll, degrees):')
    for name, a in atts.items():
        rx, ry, rz = a['euler']
        print(f'  {name:20} {a["bone"]:14} pos={[round(x, 3) for x in a["pos"]]} '
              f'qc_rot=({math.degrees(ry):.2f}, {math.degrees(rz):.2f}, {math.degrees(rx):.2f})')

    # 2. raw OMF clips with the 180 deg root fix
    print('preparing raw animation SMDs (root yaw 180) ...')
    build_raw_anims(anims)
    for a in anims:
        a['file'] = 'anims/' + a['name'] + '.smd'

    # 3. materials
    mats = copy_materials(ADDON)
    print(f'materials copied: {len(mats)}')

    # 4. raw animation libraries (1569 clips, 2 MDLs)
    libs = build_libs(anims, ADDON, args.skip_libs)

    # 5. composed player sequences -> p3 library
    composed = build_composed_anims()
    libs = libs + [LIB3_REL]

    # 6. footstep data + OGG -> WAV
    step_rows = parse_step_config(GD / 'config' / 'creatures' / 'm_stalker.ltx')
    pairs = parse_gamemtl_actor_steps(GD / 'gamemtl.xr')
    sets, mat_to_set = build_step_sounds(pairs, skip_sounds=args.skip_sounds)
    lua_path = write_lua_data(composed, step_rows, sets, mat_to_set)
    print(f'steps: rows={len(step_rows)} sets={len(sets)} materials={len(mat_to_set)} -> {lua_path.name}')

    # 7. player model MDL (attachments + collision joints)
    qc = BUILD / 'stalker.qc'
    qc.write_text(model_qc(atts, libs), encoding='utf-8')
    print('compile player model ...')
    compile_qc(qc, BUILD)
    copied = copy_compiled(MODEL_REL, ADDON)
    print('compiled:', ', '.join(copied))

    # 8. verify
    info = read_mdl_info(ADDON / 'models' / MODEL_REL)
    exp = {n: p for n, p in meta['bone_parents']}
    got = {}
    for n, p in info['bones']:
        got[n] = info['bones'][p][0] if p >= 0 else None
    errors = []
    if set(exp) != set(got):
        errors.append(f'bone set mismatch: missing={sorted(set(exp) - set(got))[:5]} '
                      f'extra={sorted(set(got) - set(exp))[:5]}')
    for n in set(exp) & set(got):
        if exp[n] != got[n]:
            errors.append(f'bone parent changed: {n} {exp[n]} -> {got[n]}')
    for name in ('eyes', 'anim_attachment_RH', 'anim_attachment_LH'):
        if name not in info['attachments']:
            errors.append(f'missing attachment {name}')
    for mat in meta['materials']:
        if not (ADDON / 'materials' / 'models' / (mat + '.vmt')).is_file():
            errors.append(f'missing VMT {mat}')
    for lib in libs:
        if not (ADDON / 'models' / lib).is_file():
            errors.append(f'missing lib {lib}')
    if not (ADDON / 'models' / MODEL_REL).with_suffix('.phy').is_file():
        errors.append('missing PHY')
    if errors:
        print('VERIFY FAILED:')
        for e in errors:
            print('  ', e)
        raise SystemExit(1)

    manifest = {
        'model': MODEL_REL,
        'source_ogf': meta['src'],
        'anim_root_yaw_deg': ANIM_ROOT_YAW_DEG,
        'bones': len(info['bones']),
        'local_seqs': info['num_seqs'],
        'attachments': info['attachments'],
        'attachment_qc': {n: {'bone': a['bone'], 'pos': a['pos'],
                              'pitch_yaw_roll_deg': [math.degrees(v) for v in
                                                     (a['euler'][1], a['euler'][2], a['euler'][0])]}
                          for n, a in atts.items()},
        'libs': libs,
        'raw_clips': len(anims),
        'composed_clips': len(composed),
        'materials': meta['materials'],
        'mdl_bytes': info['mdl_bytes'],
    }
    (BUILD / 'manifest.json').write_text(json.dumps(manifest, indent=1), encoding='utf-8')
    print(f'OK {MODEL_REL}: bones={len(info["bones"])} local_seqs={info["num_seqs"]} '
          f'attachments={info["attachments"]} composed={len(composed)} size={info["mdl_bytes"]}B')
    print('build dir:', BUILD)


if __name__ == '__main__':
    main()
