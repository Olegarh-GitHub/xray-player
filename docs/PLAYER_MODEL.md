# Плеермодель OLR (зелёный сталкер)

Реализация задачи [PLAYER_MODEL_PORT.md](PLAYER_MODEL_PORT.md): модель игрока
из OLR/X-Ray с оригинальными анимациями, оружием в руках, камерой/шагами OLR,
смертью через рэгдолл и регистрацией в sandbox.

**Аддон `xray_player` — самостоятельный** (не входит в `xray_weapons`).
`xray_weapons` не требуется для самой модели; для проверки оружия и
интеграции используется его АК-74 (`xray_test_rifle`). Все правки для
совместимости сделаны на стороне `xray_player` (см. «Интеграция с
xray_weapons»), исходники `xray_weapons` не изменяются.

## Источники и соответствие костей

| Что | OLR 2.5 | В аддоне |
|---|---|---|
| Модель | `actors/hero/stalker_hood.ogf` (актёр OLR: `act_stalker`, `act_stalker_face`, `act_ryukzak`) | `models/olr/player/stalker.mdl` |
| Скелет | 45 костей `bip01_*`, `eye_left/right`, `jaw_1`, `eyelid_1` | тот же скелет 1:1 (не ValveBiped) |
| Анимации | `actors/stalker_animation.omf` — 1569 клипов | `models/olr/player/anims/lib_stalker_p1/p2.mdl` (сырые клипы) + `lib_player_p3.mdl` (композиции `p<slot>_*`) |
| Материалы | `textures/act/act_stalker*`, `act_ryukzak` (исправленные текстуры из `_olr_research`) | `materials/models/act/` |
| Физика/рэгдолл | профиль humanoid из порта рэгдоллов | `stalker.phy` + `$collisionjoints` из `stalker_hood.qc` |
| Шаги | `config/creatures/m_stalker.ltx [stalker_step_manager]`, `gamemtl.xr` | `lua/xray/player/sh_sequences.lua` + `sound/xray_player/step/*.wav` |
| Камера | `EffectorBobbing.cpp`, `EffectorZoomInertion.cpp`, `effectors.ltx` | `lua/xray/player/cl_player_camera.lua` |

## Координаты и ориентация (важно)

Эмпирически проверено в GMod (2026-12-21/22):

- Сырой SMD в соглашении Blender (`-Y` вперёд, `+X` влево, `+Z` вверх)
  движок рисует с `+X` вперёд и `+Y` влево при `angles = 0` — так же, как
  `models/player/kleiner.mdl`. Поэтому ref-меш используется **без поворота**.
- OMF-анимации в этом пайплайне экспортированы лицом в `+Y` (на 180° от
  меша). В `tools/build_player.py` корневая кость `bip01_pelvis` каждой
  анимации повёрнута на 180° вокруг Z (`ANIM_ROOT_YAW_DEG`). Без этого
  персонаж анимируется спиной вперёд.
- `$attachment ... rotate x y z` в QC — это QAngle `(pitch, yaw, roll)`:
  `R = Rz(z) @ Ry(x) @ Rx(y)`. Наш разбор `R = Rz(c)@Ry(b)@Rx(a)` пишется
  как `rotate b c a`.
- `eyes`: на `bip01_head`, середина `eye_left/eye_right`, в игре при
  `angles = 0` оси мировые.
- `anim_attachment_RH/LH`: на `bip01_r_hand`/`bip01_l_hand`. Кадр
  строится на позе прицеливания `norm_torso_2_aim_1`: `D` = направление
  ствола (`bip01_r_hand -> bip01_l_finger1`), `up` = Z с ортогонализацией,
  `left = up × D`; столбцы `(D, left, up)` дают **вертикально
  ориентированный, совпадающий с персонажем кадр** (не зависит от крена
  кисти). В игре `attachment` повёрнут как сам игрок, поэтому
  `Config.worldmodel.angles = {0,-90,0}` компенсирует сырой
  raw→game-сдвиг (`+X` модели → мировое `+X`) и наводит ствол вперёд, а
  позиция attachment сдвинута так, чтобы компенсировать оригинальный
  `Config.worldmodel.offset = {-0.026,-0.172,0}` из `xray_weapons`
  (см. «Интеграция с xray_weapons») — итоговое смещение ствола относительно
  правой кисти нулевое. Проверено в GMod: в стойке, беге, приседе и
  перезарядке AK-74 удерживается обеими руками (кисти анимации и модель
  совпадают). Смещение и углы по-прежнему крутятся в редакторе
  «Утилиты → X-Ray Weapons» (если `xray_weapons` установлен).

## Анимации

### Сырые клипы (lib_stalker_p1/p2)

Все 1569 клипов OMF компилируются как sequences с исходными именами
(`norm_walk_fwd_0`, `norm_torso_2_reload_0`, …). Доступны через
`LookupSequence` (проверено: 1572 sequence у модели с include).

### Композиции (lib_player_p3)

В OMF часть клипов — только верх тела (`norm_torso_<slot>_<action>*`), часть —
только ноги (`norm_*`, `cr_*`), а `*_aim_2/3`, `*_escape_0` уже содержат
ноги. `build_player.py` собирает 178 последовательностей `p<slot>_<state>`:

- слот = `CHudItem::animation_slot()` (torso index): `0` без оружия, `1`
  пистолет, `2` винтовка (AK-74 в OLR — `animation_slot = 2`), `7` граната;
  прочие классы сводятся к 2;
- для каждого состояния ноги берутся из legs-клипа, 35 верхних костей (всё
  от `bip01_spine` вверх, включая руки/пальцы/голову) — из torso-клипа
  (одинаковое число кадров — 1:1, иначе ресемплинг по циклу; экшены —
  по времени);
- состояния: `idle, aim, walk_{fwd,back,ls,rs}, run_{fwd,back,ls,rs,
  fwd_ls,fwd_rs,back_ls,back_rs}, sprint_{fwd,ls,rs}, jump_{begin,idle,end,
  end1}, cidle, caim, cwalk_*, crun_*, cjump_*`;
- экшены поверх стоячего/присевшего idle: `attack, attack_zoom, attack_end,
  reload, reload1/2, draw, holster, drop` (+ суффикс `_c` для приседа);
  скорости воспроизведения: attack ×2.0, reload ×1.7 (как HUD AK-74);
- смерти: `p_death` (`norm_death_0`), `p_death_crouch` (`cr_death_0`).

Для каждого клипа в `sh_sequences.lua` записаны `frames`, `loop`, `stride`
(оценка длины шага цикла по амплитуде ступней, units/cycle) и `legs` (ключ
таблицы шагов).

### Контроллер (`lua/xray/player/sh_player_anim.lua`)

`GM:CalcMainActivity` + `GM:UpdateAnimation` (shared, работает в SP и MP):

- модель определяется по активному оружию; направление движения — по
  проекции скорости на `EyeAngles():Forward()/Right()`, 4 направления для
  шага/приседа, 8 для бега;
- порог бега (подогнан под штатные скорости GMod ~200 u/s стоя, ~100 u/s
  с `IN_SPEED`/в приседе): `>140` u/s (стоя), `>85` u/s (присед) — при
  обычном движении GMod играет OLR run-клип (4.6 м/с), при `IN_SPEED` —
  walk; спринт при `>300` u/s или `ply.XraySprinting`;
- в воздухе — `jump_begin` (взлёт, `vel.z > 40`) / `jump_idle`, после
  приземления 0.25 с — `jump_end`;
- цикл считается из пройденной дистанции: `cycles/sec = speed / stride`,
  ограничение `[0.35, 2.2]`; для не-цикловых клипов — по времени и
  `meta.speed`;
- действия верхнего тела: смена `XrayShotSeq` → `attack`/`attack_zoom`
  (при `XrayAimFactor > 0.5`), состояния `Reload/Misfire/GrenadeReload` →
  `reload`, `Showing/Hiding` → `draw/holster`.

### Смерть → рэгдолл

Сервер (`DoPlayerDeath`): проигрывает `p_death`/`p_death_crouch`, рассылает
клиентам `xray_player_death` (длительность/присед), повторяет побочные
эффекты базового gamemode (`AddDeaths`, фраги), а через длительность клипа
вызывает `ply:CreateRagdoll()` (если не `DMG_REMOVENORAGDOLL`). Клиенты видят
анимацию смерти, затем физику.

## Шаги

- Тайминги: все 132 записи `[stalker_step_manager]` разобраны из
  `m_stalker.ltx`; шаг срабатывает при пересечении `time1/time2` фазы цикла
  (`cycles`, `power1/power2`) — как `CStepManager::update`.
- Звуки: `gamemtl.xr`, пары материала `creatures\actor` с 54 поверхностями;
  OGG из `sounds/material/human|actor/step` сконвертированы в WAV
  (`sound/xray_player/step`, 54 файла, 18 наборов).
- В игре сервер делает `TraceLine` под ступнёй, берёт
  `util.GetSurfacePropName(MatType)` → `surfaceMap` → `materialSet` →
  случайный WAV набора; громкость = `power * 0.8`, позиция — кость
  `bip01_l_foot`/`bip01_r_foot`.
- Стандартные шаги GMod подавляются хуком `PlayerFootstep`.

## Камера

`cl_player_camera.lua` (`CalcView`, только LocalPlayer, наша модель):

- `CEffectorBobbing`: `run/walk` амплитуды и скорости из `effectors.ltx`,
  `CROUCH_FACTOR = 0.75`, `SPEED_REMINDER = 5`, `isActorAccelerated` с
  учётом прицеливания; `p.y += |sin(ST)*A|*reminder` (вверх), углы
  `HPB = (cosA, sinA, cosA)`; при прицеливании амплитуда × `(1-0.35*aim)`;
- `CEffectorZoomInertion`: случайная цель в радиусе
  `max(disp*0.001, 0.004)` рад, линейное перемещение за `300 мс`, смещение
  направления на `(x -> yaw, y -> pitch)` при `aim > 0.5`;
- `XRAY_WEAPONS.Client.Bobbing.Update` оборачивается на лету
  (`B.XrayPlayerWrapped = true`): пока `XRAY_PLAYER.CameraActive` (хук
  применил эффекты в 1p), он возвращает нули — копия покачивания
  вьюмодели не дублирует камеру; исходник `cl_bobbing.lua` в `xray_weapons`
  не тронут;
- хук не возвращает вид в третьем лице (`ply:ShouldDrawLocalPlayer()`), так
  что штатная third-person камера и её рендер модели не перехватываются;
- `cl_inertion`/`cl_recoil`/`cl_scope` не тронуты: ПСО-1 работает как раньше.

## Реакция на наклон камеры (pitch)

`lua/xray/player/cl_player_aim.lua` (хук `PrePlayerDraw`, клиент, только для
`stalker.mdl`): как у сурсовых плеермоделей, модель наклоняется вслед за
вертикалью взгляда. `EyeAngles().p` (клампится в ±89°) распределяется по
цепочке костей: `bip01_spine` 0.10, `spine1` 0.15, `spine2` 0.20,
`bip01_neck` 0.30, `bip01_head` 0.25 (сумма 1.0; ключицы в скелете OLR —
дети `bip01_neck`, поэтому руки и оружие тоже наклоняются, ~75% pitch).
Для каждой кости берётся текущая мировая матрица (`GetBoneMatrix`), ось
наклона — горизонтальный вектор «влево» игрока (`EyeAngles().y`), локальный
поворот `R_w^T * R_axis * R_w` переводится в `Angle(pitch, yaw, roll)` и
ставится через `ManipulateBoneAngles(idx, ang, false)`. Работает для
локального игрока в 3-м лице и для чужих игроков (их `EyeAngles`
реплицируются). В 1-м лице модель не рисуется — эффект не влияет на HUD.

Проверено в GMod (скриншоты в профиль, pitch −50/0/+50): при взгляде вверх
голова отклоняется назад, корпус и AK-74 поднимаются; при взгляде вниз —
наклон вперёд и оружие опускается; ошибок Lua нет.

## Первый вид

Схема — существующая отдельная вьюмодель оружия (`wpn_ak74_hud.mdl`) +
камерные эффекторы выше. Своя модель в первом лице не рисуется движком
(`ShouldDrawLocalPlayer`), в третьем — рисуется и держит worldmodel по
`anim_attachment_RH`. Рендер рук/тела в 1p (`PostDrawOpaqueRenderables`) не
делался — отдельная опциональная ветка.

## Интеграция с `xray_weapons` (без правки его файлов)

- **Слот оружия**: `sh_player_anim.weaponSlot()` берёт `wep.Config.animSlot`,
  иначе `slotByClass`, иначе по `Config.holdType` (`ar2`/`rifle`/`smg` → 2,
  `pistol` → 1 и т.д.); у АК-74 из `xray_weapons` `holdType = "ar2"` → слот 2.
- **Смещение worldmodel**: `xray_weapons` применяет
  `Config.worldmodel.offset = {-0.026, -0.172, 0} м` в осях attachment
  (Forward=+X, Right=−Y, Up=+Z). В `compute_attachments()` позиция
  `anim_attachment_RH` сдвигается на `-R_local * q`, где
  `q = (offF, -offR, offU) * 39.37`, что точно гасит это смещение. Если
  поменять дефолты в `xray_test_rifle/shared.lua`, обновить
  `WM_OFFSET_R/U/F` в `tools/build_player.py` и пересобрать модель.
- **Покачивание вьюмодели**: рантайм-обёртка `Bobbing.Update` в
  `cl_player_camera.lua` (см. «Камера»).
- **Остальные API `xray_weapons`** (состояние FSM `GetStateName`,
  `GetXrayShotSeq`, `XrayAimFactor`, `XrayScopeActive`) опциональны:
  проверяются на наличие, при отсутствии используется базовое поведение.

## Управление и настройки

- ConVar `xray_player_model` (1/0, архивный) — подменять модель игрока;
  `PlayerSetModel` + страховка в `PlayerPostThink`. Модель ставится через
  `FindMetaTable('Entity').SetModel` (родной C-метод): популярный
  Enhanced PlayerModel Selector подменяет `Player.SetModel` Lua-обёрткой и
  блокирует смену модели, если включён его `sv/cl_playermodel_selector_force`
  — обход работает в обе стороны (проверено с этим аддоном).
- ConVar `xray_player_camera` (1/0, архивный) — камера-эффекторы.
- Worldmodel AK-74: `Config.worldmodel` (`xray_test_rifle/shared.lua`) и
  ползунки в «Утилиты → X-Ray Weapons → Камера и оружие».
- Класс `xray_stalker` зарегистрирован в `player_manager` и виден в
  sandbox-меню выбора модели.
- Для теста в консоли: `give xray_test_rifle` (это полное имя класса
  SWEP; `weapon_xray_test_rifle` не существует), `xray_wpn_reset` — сброс
  ползунков оружия к значениям из Config.

## Сборка

Запускать из корня аддона `garrysmod/addons/xray_player` (пути к исходникам
OLR и `studiomdl` зашиты в `tools/build_player.py`):

```powershell
python tools/build_player.py               # полная сборка (~2 мин)
python tools/build_player.py --skip-libs   # пересобрать композиции и модель
```

Шаги: ref/PHY SMD → root-yaw 180° для всех 1569 SMD → материалы → libs
p1/p2 → композиции p3 (178 seq) → WAV шагов + `sh_sequences.lua` → QC с
attachment'ами и `$collisionjoints` → studiomdl → проверка костей/родителей/
attachment'ов/VMT/PHY.

## Живой тест в GMod (2026-12-22)

Проверено автоматическими сценариями на `gm_construct` (sandbox, listen
server, Enhanced PlayerModel Selector включён):

| Что | Результат |
|---|---|
| Подмена модели | `models/olr/player/stalker.mdl` у хоста, `seqcount=1751`, `LookupSequence('p2_idle')=1655`, `p2_attack=1689`, `p2_reload=1695`, `p2_run_fwd=1660`, `p_death=1749` |
| Attachment'ы | `eyes=1`, `anim_attachment_RH=2`, `anim_attachment_LH=3`, позиции/углы валидны |
| Состояния 3-го лица | idle → `p2_idle` (1697 после draw), бег 200 u/s → `p2_run_fwd`, присед → `p2_cidle`, атака в приседе → `p2_attack_c`, перезарядка → `p2_reload`, возврат → `p2_idle` |
| Оружие в руках | AK-74 в `anim_attachment_RH`, в стойке/беге/приседе/перезарядке кисти и модель оружия совпадают (скриншоты с фронтальной камеры) |
| Первый вид | HUD-вьюмодель AK-74 + OLR-руки рисуется, `xray_player_camera=1` не ломает вид при ходьбе |
| Шаги | обёртка `EmitSound`: 7 шагов за 1.6 с бега и ещё 10 за 1.5 с ходьбы в 1p (`xray_player/step/tmp_default*.wav` на бетоне); `A.SetForSurface(surfaceprop)` маппит металл/траву/бетон |
| Смерть | `DoPlayerDeath` → задержка клипа → `GetRagdollEntity()` валиден, класс `hl2mp_ragdoll` (рэгдолл GMod), `GetPhysicsObject() ~= nil`, модель `stalker.mdl` |
| Камера | в третьем лице хук `CalcView` возвращает `nil` (камера движка), в первом — эффекторы работают, ошибок в `console.log` нет |
| Прицел / ПСО-1 | `+attack2`: FOV 65 → 60 (мех. прицел, мушка по центру), с `xray_attach scope toggle` → FOV 18.2 и сетка ПСО-1; `xray_player_camera=1` не мешает |
| Наклон камеры (pitch) | `EyeAngles().p` = −50/0/+50: модель наклоняет голову/корпус/руки с AK-74 по направлению взгляда (скриншоты в профиль), ошибок Lua нет |

Ограничения и что осталось:

- В самом GMod `kill`-камера не рисует модель мёртвого игрока, поэтому
  клип смерти виден только по тому, что рэгдолл создаётся из конечной позы
  клипа после задержки (~1.3 с); в мультиплеере не проверялось.
- Мультиплеер (чужие игроки, синхронизация шагов/анимаций) не тестировался —
  нужен второй клиент.
- ПСО-1 проверен визуально (FOV 18.2, сетка ПСО-1, мех. прицел FOV 60);
  модуль оптики не менялся.
- Попытка создать бота для проверки «чужого игрока» в SP: `player.CreateNextBot`
  в sandbox SP вернул false, поэтому MP-проверка требует второго клиента.
- Слоты 3/4/5/6/8..13 не собирались (используются клипы слота 2 с
  фолбэком); граната (7) собрана без `reload` (в OMF у 7-го слота его нет).
- Спринт-клипы включаются только при `ply.XraySprinting = true` или
  скорости > 300 u/s (в ванильном GMod спринта нет).
- Модель не ValveBiped: аддоны, ищущие кости `ValveBiped.*` на игроке,
  её не увидят (осознанный выбор в пользу 1:1 скелета OLR).
