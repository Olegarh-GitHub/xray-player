-- OLR first-person camera effects (client):
--   * CEffectorBobbing (EffectorBobbing.cpp + effectors.ltx [bobbing_effector])
--   * CEffectorZoomInertion (EffectorZoomInertion.cpp + [zoom_inertion_effector])
-- Applied in CalcView so the HUD weapon (positioned relative to the camera)
-- follows the same motion. xray_weapons' viewmodel bobbing is skipped at
-- runtime while CameraActive (runtime wrapper below; xray_weapons untouched).
XRAY_PLAYER = XRAY_PLAYER or {}

local UNITS = 39.37

local BOBBING = {
    runAmplitude = 0.0075,
    walkAmplitude = 0.005,
    limpAmplitude = 0.011,
    runSpeed = 10.0,
    walkSpeed = 7.0,
    limpSpeed = 6.0,
    crouchFactor = 0.75,
    speedReminder = 5.0,
    aimScale = 0.35,
}

local EZI = {
    dispMin = 0.004,
    speedMin = 0.000005,
    zoomAimDispK = 0.001,
    zoomAimSpeedK = 0.025,
    deltaTime = 300,
    aimDispRad = 0.0021, -- ~0.12 deg (actor disp_aim * cartridge k_disp)
}

CreateConVar('xray_player_camera', '1', { FCVAR_ARCHIVE, FCVAR_DONTRECORD },
    'OLR player camera bobbing and zoom sway (1/0)')

local state = {
    time = 0,
    reminder = 0,
    eziTime = 0,
    eziCur = { 0, 0 },
    eziLast = { 0, 0 },
    eziTarget = { 0, 0 },
}

XRAY_PLAYER.CameraActive = false

local function updateZoomInertion(zoom, aim, dt)
    if not (zoom and aim > 0.5) then
        state.eziTime = 0
        state.eziCur[1], state.eziCur[2] = 0, 0
        state.eziLast[1], state.eziLast[2] = 0, 0
        state.eziTarget[1], state.eziTarget[2] = 0, 0
        return 0, 0
    end
    local radius = math.max(EZI.aimDispRad * EZI.zoomAimDispK, EZI.dispMin)
    state.eziTime = state.eziTime + dt * 1000
    if state.eziTime >= EZI.deltaTime or state.eziTime == 0 then
        while state.eziTime >= EZI.deltaTime do
            state.eziTime = state.eziTime - EZI.deltaTime
            state.eziLast[1], state.eziLast[2] = state.eziTarget[1], state.eziTarget[2]
            local half = radius * 0.5
            state.eziTarget[1] = math.Rand(-half, half)
            state.eziTarget[2] = math.Rand(-half, half)
        end
    end
    local f = math.Clamp(state.eziTime / EZI.deltaTime, 0, 1)
    for i = 1, 2 do
        state.eziCur[i] = state.eziLast[i] + (state.eziTarget[i] - state.eziLast[i]) * f
    end
    -- current point is a small direction offset: x -> yaw, y -> pitch (radians)
    return state.eziCur[1], state.eziCur[2]
end

-- Skip xray_weapons' viewmodel bobbing while our CalcView bobbing is active.
-- Hooked at runtime so the xray_weapons addon stays unmodified.
local function patchWeaponBobbing()
    local XW = XRAY_WEAPONS
    local B = XW and XW.Client and XW.Client.Bobbing
    if not B or B.XrayPlayerWrapped then return end
    local orig = B.Update
    if type(orig) ~= 'function' then return end
    B.XrayPlayerWrapped = true
    B.Update = function(weapon, owner, dt)
        if XRAY_PLAYER.CameraActive then
            return Vector(0, 0, 0), Angle(0, 0, 0)
        end
        return orig(weapon, owner, dt)
    end
end
hook.Add('InitPostEntity', 'XrayPlayer.WrapBobbing', patchWeaponBobbing)
timer.Simple(0, patchWeaponBobbing)

hook.Add('CalcView', 'XrayPlayer.Camera', function(ply, pos, angles, fov)
    XRAY_PLAYER.CameraActive = false
    patchWeaponBobbing()
    if not IsValid(ply) or ply ~= LocalPlayer() then return end
    if ply:GetModel() ~= XRAY_PLAYER.MODEL_PATH then return end
    if not ply:Alive() then return end
    -- First-person effects only: third-person cameras must follow the player.
    if ply.ShouldDrawLocalPlayer and ply:ShouldDrawLocalPlayer() then return end
    local cv = GetConVar('xray_player_camera')
    if cv and not cv:GetBool() then return end
    XRAY_PLAYER.CameraActive = true

    local dt = math.Clamp(FrameTime(), 0, 0.1)
    local vel = ply:GetVelocity()
    local speed = vel:Length2D()
    local moving = ply:OnGround() and speed > 30

    -- CEffectorBobbing::Process
    local target = moving and 1 or 0
    state.reminder = math.Clamp(state.reminder +
        (target == 1 and BOBBING.speedReminder or -BOBBING.speedReminder) * dt, 0, 1)

    local wep = ply:GetActiveWeapon()
    local aim = (IsValid(wep) and wep.XrayAimFactor) or 0
    local zoom = IsValid(wep) and (wep.XrayScopeActive or aim > 0.5) and true or false

    local origin, viewAngles = pos, angles
    if state.reminder > 0 then
        state.time = state.time + dt
        local k = ply:Crouching() and BOBBING.crouchFactor or 1.0
        -- isActorAccelerated(mstate, ZoomMode): running unless walking key / zoom
        local slowKey = ply.KeyDown and ply:KeyDown(IN_SPEED)
        local accel = (not slowKey) and speed > 160 and not zoom
        local A, ST
        if accel then
            A = BOBBING.runAmplitude * k
            ST = BOBBING.runSpeed * state.time * k
        else
            A = BOBBING.walkAmplitude * k
            ST = BOBBING.walkSpeed * state.time * k
        end
        local ampScale = 1 - BOBBING.aimScale * aim
        local sinA = math.abs(math.sin(ST) * A) * state.reminder * ampScale
        local cosA = math.cos(ST) * A * state.reminder * ampScale
        -- p.y += _sinA (X-Ray Y is up -> Source Z/up); dangle HPB = (cosA, sinA, cosA)
        origin = pos + angles:Up() * (sinA * UNITS)
        viewAngles = Angle(
            angles.p + math.deg(sinA),
            angles.y + math.deg(cosA),
            angles.r + math.deg(cosA))
    end

    local yawOff, pitchOff = updateZoomInertion(zoom, aim, dt)
    if yawOff ~= 0 or pitchOff ~= 0 then
        viewAngles = Angle(viewAngles.p + math.deg(pitchOff),
            viewAngles.y + math.deg(yawOff), viewAngles.r)
    end

    return { origin = origin, angles = viewAngles, fov = fov }
end)
