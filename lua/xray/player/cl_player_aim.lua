-- Procedural view-pitch reaction for the OLR player model. The engine only
-- yaws players with the view; Source playermodels additionally nod their
-- torso/neck/head with the camera pitch. Distribute EyeAngles().p across the
-- spine/neck/head chain (clavicles are children of the neck in the OLR
-- skeleton, so the weapon hands follow too) and apply as bone offsets right
-- before the player is drawn. Works for the local player in third person and
-- for every other player (EyeAngles is networked).
XRAY_PLAYER = XRAY_PLAYER or {}

local DISTRIBUTION = {
    { 'bip01_spine',  0.10 },
    { 'bip01_spine1', 0.15 },
    { 'bip01_spine2', 0.20 },
    { 'bip01_neck',   0.30 },
    { 'bip01_head',   0.25 },
}

local SIN, COS, ASIN, ATAN2, SQRT = math.sin, math.cos, math.asin, math.atan2, math.sqrt
local RAD, DEG = math.rad, math.deg

-- Source Angle(pitch, yaw, roll) -> R = Rz(yaw) @ Ry(pitch) @ Rx(roll)
local function angleMat(a)
    local p, y, r = RAD(a.p), RAD(a.y), RAD(a.r)
    local cp, sp = COS(p), SIN(p)
    local cy, sy = COS(y), SIN(y)
    local cr, sr = COS(r), SIN(r)
    return {
        { cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr },
        { sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr },
        { -sp,     cp * sr,                cp * cr },
    }
end

local function matAngle(R)
    local sy = math.Clamp(-R[3][1], -1, 1)
    local ry = ASIN(sy)
    local rx, rz
    if math.abs(COS(ry)) > 1e-6 then
        rx = ATAN2(R[3][2], R[3][3])
        rz = ATAN2(R[2][1], R[1][1])
    else
        rx = ATAN2(-R[2][3], R[2][2])
        rz = 0
    end
    -- R = Rz(rz) @ Ry(ry) @ Rx(rx) == Angle(pitch = ry, yaw = rz, roll = rx)
    return Angle(DEG(ry), DEG(rz), DEG(rx))
end

local function matMul(a, b)
    local o = {}
    for i = 1, 3 do
        local ai = a[i]
        o[i] = {
            ai[1] * b[1][1] + ai[2] * b[2][1] + ai[3] * b[3][1],
            ai[1] * b[1][2] + ai[2] * b[2][2] + ai[3] * b[3][2],
            ai[1] * b[1][3] + ai[2] * b[2][3] + ai[3] * b[3][3],
        }
    end
    return o
end

local function matT(m)
    return {
        { m[1][1], m[2][1], m[3][1] },
        { m[1][2], m[2][2], m[3][2] },
        { m[1][3], m[2][3], m[3][3] },
    }
end

-- Rodrigues rotation about a unit axis (column-vector convention).
local function axisRot(ax, ay, az, t)
    local c, s, k = COS(t), SIN(t), 1 - COS(t)
    return {
        { k * ax * ax + c,      k * ax * ay - s * az, k * ax * az + s * ay },
        { k * ax * ay + s * az, k * ay * ay + c,      k * ay * az - s * ax },
        { k * ax * az - s * ay, k * ay * az + s * ax, k * az * az + c },
    }
end

local function boneList(ply)
    local cache = ply.XrayAimBones
    if cache and cache.model == ply:GetModel() then return cache end
    cache = { model = ply:GetModel(), bones = {} }
    for _, def in ipairs(DISTRIBUTION) do
        local idx = ply:LookupBone(def[1])
        if idx then
            cache.bones[#cache.bones + 1] = { idx = idx, weight = def[2] }
        end
    end
    ply.XrayAimBones = cache
    return cache
end

hook.Add('PrePlayerDraw', 'XrayPlayer.AimPitch', function(ply)
    if not IsValid(ply) or not ply:IsPlayer() then return end
    if ply:GetModel() ~= XRAY_PLAYER.MODEL_PATH then return end

    local eye = ply:EyeAngles()
    local pitch = math.Clamp(eye.p, -89, 89)
    -- Horizontal left axis in world space for the current yaw.
    local yaw = RAD(eye.y)
    local lx, ly = -SIN(yaw), COS(yaw)
    local bones = boneList(ply).bones

    for i = 1, #bones do
        local def = bones[i]
        local M = ply:GetBoneMatrix(def.idx)
        if M then
            local rw = angleMat(M:GetAngles())
            local ra = axisRot(lx, ly, 0, RAD(pitch) * def.weight)
            local localRot = matMul(matMul(matT(rw), ra), rw)
            ply:ManipulateBoneAngles(def.idx, matAngle(localRot), false)
        end
    end
end)
