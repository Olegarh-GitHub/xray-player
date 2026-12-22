-- X-Ray player model module entry point: generated sequence/step data,
-- player class registration, animation controller and client camera effects.
AddCSLuaFile()

XRAY_PLAYER = XRAY_PLAYER or {}

local SHARED_MODULES = {
    'xray/player/sh_sequences.lua',
    'xray/player/sh_player.lua',
    'xray/player/sh_player_anim.lua',
}

local CLIENT_MODULES = {
    'xray/player/cl_player_camera.lua',
    'xray/player/cl_player_aim.lua',
}

for _, f in ipairs(SHARED_MODULES) do
    if SERVER then AddCSLuaFile(f) end
    include(f)
end
for _, f in ipairs(CLIENT_MODULES) do
    if SERVER then AddCSLuaFile(f) else include(f) end
end
