-- OLR player model: registration in the standard sandbox playermodel list and
-- server-side model assignment. The class stays selectable in the sandbox
-- playermodel menu via player_manager.
XRAY_PLAYER = XRAY_PLAYER or {}

XRAY_PLAYER.MODEL_CLASS = 'xray_stalker'
XRAY_PLAYER.MODEL_PATH = 'models/olr/player/stalker.mdl'
XRAY_PLAYER.MODEL_NAME = 'Сталкер OLR (зелёный комбинезон)'
XRAY_PLAYER.HANDS_MODEL = 'models/weapons/c_arms_citizen.mdl'

CreateConVar('xray_player_model', '1', { FCVAR_ARCHIVE, FCVAR_DONTRECORD },
    'Replace every player model with the OLR stalker (1) or keep the selected playermodel (0)')

function XRAY_PLAYER.ModelEnabled()
    local cv = GetConVar('xray_player_model')
    return (not cv) or cv:GetBool()
end

function XRAY_PLAYER.Is(ply)
    return IsValid(ply) and ply:GetModel() == XRAY_PLAYER.MODEL_PATH
end

function XRAY_PLAYER.Register()
    if not player_manager then return end
    player_manager.AddValidModel(XRAY_PLAYER.MODEL_CLASS, XRAY_PLAYER.MODEL_PATH,
        XRAY_PLAYER.MODEL_NAME, 'X-Ray')
    player_manager.AddValidHands(XRAY_PLAYER.MODEL_CLASS, XRAY_PLAYER.HANDS_MODEL, 0, '0000000')
end

XRAY_PLAYER.Register()

if SERVER then
    -- Enhanced PlayerModel Selector (and similar addons) replace the Player
    -- metatable's SetModel with a Lua wrapper that blocks model changes.
    -- The unmodified C method lives on Entity's metatable.
    local RAW_SETMODEL = FindMetaTable('Entity') and FindMetaTable('Entity').SetModel

    function XRAY_PLAYER.ForceModel(ply)
        if not IsValid(ply) or not XRAY_PLAYER.ModelEnabled() then return end
        if ply:GetModel() == XRAY_PLAYER.MODEL_PATH then return end
        if RAW_SETMODEL then
            RAW_SETMODEL(ply, XRAY_PLAYER.MODEL_PATH)
        else
            ply:SetModel(XRAY_PLAYER.MODEL_PATH)
        end
    end

    -- hook.Call runs added hooks BEFORE GM:PlayerSetModel; returning a value
    -- overrides the gamemode function, so the cl_playermodel default (or
    -- another playermodel addon's hook) does not fight the OLR model.
    hook.Add('PlayerSetModel', 'XrayPlayer.Model', function(ply)
        if not XRAY_PLAYER.ModelEnabled() then return end
        XRAY_PLAYER.ForceModel(ply)
        return true
    end)

    hook.Add('PlayerSpawn', 'XrayPlayer.Reset', function(ply)
        if IsValid(ply) then
            ply.XrayAnimState = nil
            ply.XrayDeathStart = nil
            ply.XrayDeathDur = nil
            ply.XrayDeathCrouch = nil
        end
    end)

    -- Safety net for addons that reassign the model after PlayerSetModel.
    hook.Add('PlayerPostThink', 'XrayPlayer.Model', function(ply)
        XRAY_PLAYER.ForceModel(ply)
    end)
end
