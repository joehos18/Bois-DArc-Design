-- VECTRIC LUA SCRIPT
require "strict"

local socket_ok, socket = pcall(require, "socket")
local BD_IMPORTS_ROOT = "C:\\Users\\jhos1\\Claude\\cozycad\\imports\\vcarve"
local BD_HOST = "127.0.0.1"
local BD_PORT = 8765

-- Safe property getter for opaque luabind objects
local function safe_get(obj, key, default_val)
    if obj == nil then return default_val end
    local ok, val = pcall(function() return obj[key] end)
    if ok and val ~= nil then return val end
    return default_val
end

-- Safe filename sanitizer
local function safe_name(s)
    if type(s) ~= "string" or s == "" then return "VCarve_Job" end
    local cleaned = s:gsub('[<>:"/\\|%?%*]+', "_"):gsub("^%s+", ""):gsub("%s+$", "")
    if cleaned == "" then return "VCarve_Job" end
    return cleaned
end

-- Minimal pure-Lua JSON encoder (required because Vectric blocks external require)
local function json_escape(s)
    local out = tostring(s)
    out = out:gsub("\\", "\\\\")
    out = out:gsub('"', '\\"')
    out = out:gsub("\r", "\\r")
    out = out:gsub("\n", "\\n")
    out = out:gsub("\t", "\\t")
    return '"' .. out .. '"'
end

local function is_array(t)
    local max_i = 0
    local count = 0
    for k, _ in pairs(t) do
        if type(k) ~= "number" or k < 1 or math.floor(k) ~= k then
            return false
        end
        if k > max_i then max_i = k end
        count = count + 1
    end
    return max_i == count
end

local function json_encode(v)
    local tv = type(v)
    if v == nil then
        return "null"
    elseif tv == "boolean" then
        return v and "true" or "false"
    elseif tv == "number" then
        if v ~= v or v == math.huge or v == -math.huge then
            return "null"
        end
        return string.format("%.6g", v)
    elseif tv == "string" then
        return json_escape(v)
    elseif tv == "table" then
        local parts = {}
        if is_array(v) then
            for i = 1, #v do
                parts[#parts + 1] = json_encode(v[i])
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, val in pairs(v) do
                if val ~= nil then
                    parts[#parts + 1] = json_escape(tostring(k)) .. ":" .. json_encode(val)
                end
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return json_escape(tostring(v))
end

-- Infer VCarve toolpath type from name / properties
local function infer_tp_type(tp, name)
    local low = tostring(name or ""):lower()
    local is3d = safe_get(tp, "Is3D", false)
    if is3d then
        if low:find("rough") then return "3d_roughing" end
        return "3d_finishing"
    end
    if low:find("v%-?carve") or low:find("v carve") then return "vcarve" end
    if low:find("inlay") then return "inlay" end
    if low:find("pocket") or low:find("clear") then return "pocket" end
    if low:find("drill") then return "drill" end
    if low:find("flut") then return "fluting" end
    if low:find("prism") then return "prism" end
    if low:find("chamfer") then return "chamfer" end
    if low:find("engrav") then return "quick_engrave" end
    if low:find("mould") or low:find("mold") then return "moulding" end
    if low:find("rough") then return "3d_roughing" end
    if low:find("finish") then return "3d_finishing" end
    return "profile"
end

-- Extract tool metadata from a VCarve Tool object
local function extract_tool(tool, in_mm)
    local info = {}
    if tool == nil then return info end
    local scale = in_mm and (1.0 / 25.4) or 1.0
    local tname = safe_get(tool, "Name", nil)
    if tname then info.name = tostring(tname) end
    local tnum = safe_get(tool, "ToolNumber", nil)
    if type(tnum) == "number" then info.number = math.floor(tnum) end
    local tdia = safe_get(tool, "ToolDia", nil)
    if type(tdia) == "number" and tdia > 0 then info.diameter_in = tdia * scale end
    local sd = safe_get(tool, "Stepdown", nil)
    if type(sd) == "number" and sd > 0 then info.stepdown_in = sd * scale end
    local so = safe_get(tool, "Stepover", nil)
    if type(so) == "number" and so > 0 then info.stepover_in = so * scale end
    local va = safe_get(tool, "VBitAngle", nil)
    if type(va) == "number" and va > 0 then info.angle_deg = va end
    local rpm = safe_get(tool, "SpindleSpeed", nil)
    if type(rpm) == "number" and rpm > 0 then info.rpm = math.floor(rpm) end

    local feed = safe_get(tool, "FeedRate", nil)
    local plunge = safe_get(tool, "PlungeRate", nil)
    local units = safe_get(tool, "RateUnits", nil)
    local rate_to_ipm = 1.0
    if units == Tool.INCHES_SEC then
        rate_to_ipm = 60.0
    elseif units == Tool.MM_SEC then
        rate_to_ipm = 60.0 / 25.4
    elseif units == Tool.MM_MIN then
        rate_to_ipm = 1.0 / 25.4
    elseif in_mm then
        rate_to_ipm = 1.0 / 25.4
    end
    if type(feed) == "number" and feed > 0 then info.feed_ipm = feed * rate_to_ipm end
    if type(plunge) == "number" and plunge > 0 then info.plunge_ipm = plunge * rate_to_ipm end

    local ttype = safe_get(tool, "ToolType", nil)
    if ttype == Tool.VBIT then
        info.type = "vbit"
    elseif ttype == Tool.BALL_NOSE then
        info.type = "ball_nose"
    elseif ttype == Tool.THROUGH_DRILL then
        info.type = "drill"
    elseif ttype == Tool.ENGRAVING then
        info.type = "engraving"
    else
        info.type = "end_mill"
    end
    return info
end

-- Walk ToolpathManager safely using the required 2-value iterator
local function collect_toolpaths(in_mm)
    local ops = {}
    local scale = in_mm and (1.0 / 25.4) or 1.0
    local ok_mgr, mgr = pcall(function() return ToolpathManager() end)
    if not ok_mgr or mgr == nil then return ops end

    local ok_pos, pos = pcall(function() return mgr:GetHeadPosition() end)
    if not ok_pos or pos == nil then return ops end

    local count = 0
    while pos ~= nil and count < 500 do
        local ok_next, tp, next_pos = pcall(function() return mgr:GetNext(pos) end)
        if not ok_next then break end
        pos = next_pos
        count = count + 1
        if tp ~= nil then
            local name = tostring(safe_get(tp, "Name", "Toolpath " .. tostring(count)))
            local cut_d = safe_get(tp, "CutDepth", nil)
            local start_d = safe_get(tp, "StartDepth", nil)
            local tool = safe_get(tp, "Tool", nil)
            local op = {
                name = name,
                source_type = infer_tp_type(tp, name),
                tool = extract_tool(tool, in_mm),
            }
            if type(cut_d) == "number" and cut_d > 0 then
                op.depth_in = cut_d * scale
            end
            if type(start_d) == "number" and start_d > 0 then
                op.start_depth_in = start_d * scale
            end
            ops[#ops + 1] = op
        end
    end
    return ops
end

-- Notify Bois D'Arc Design local HTTP engine via LuaSocket (no console window)
local function notify_bd_engine(manifest_path, doc_name)
    if not socket_ok or socket == nil then
        return false, "LuaSocket unavailable"
    end
    local body = json_encode({
        caller = "VCarvePro",
        command = "import_bridge_bundle",
        args = {
            manifest_path = manifest_path,
            doc = doc_name,
        },
    })
    local tcp = socket.tcp()
    if not tcp then return false, "Could not create socket" end
    tcp:settimeout(5)
    local ok_conn, err_conn = tcp:connect(BD_HOST, BD_PORT)
    if not ok_conn then
        pcall(function() tcp:close() end)
        return false, "BD engine not running on :8765 (" .. tostring(err_conn) .. ")"
    end
    local req = table.concat({
        "POST /call HTTP/1.1",
        "Host: 127.0.0.1:8765",
        "Content-Type: application/json",
        "Content-Length: " .. tostring(#body),
        "Connection: close",
        "",
        body,
    }, "\r\n")
    tcp:send(req)
    local chunks = {}
    while true do
        local chunk, err, partial = tcp:receive(4096)
        if chunk then
            chunks[#chunks + 1] = chunk
        else
            if partial and #partial > 0 then chunks[#chunks + 1] = partial end
            break
        end
    end
    pcall(function() tcp:close() end)
    local resp = table.concat(chunks, "")
    if resp:find('"ok"%s*:%s*true') then
        return true, "Imported straight into Bois D'Arc Design!"
    end
    return false, "Saved bundle (BD engine response: " .. resp:sub(1, 140) .. ")"
end

function main(script_path)
    local job = VectricJob()
    if not job.Exists then
        DisplayMessageBox("Open a VCarve Pro job first, then run Send to Bois D'Arc Design.")
        return false
    end

    local mtl = MaterialBlock()
    local in_mm = safe_get(job, "InMM", false) and true or false
    local scale = in_mm and (1.0 / 25.4) or 1.0
    local w_in = (safe_get(job, "Width", 12.0) or 12.0) * scale
    local h_in = (safe_get(job, "Height", 12.0) or 12.0) * scale
    local t_in = (safe_get(mtl, "Thickness", 0.75) or 0.75) * scale

    local raw_name = safe_get(job, "Name", nil) or safe_get(job, "JobName", nil) or "VCarve_Job"
    local doc_name = safe_name(tostring(raw_name):gsub("%.crv3?d?$", ""))
    local stamp = os.date("%Y%m%d_%H%M%S")
    local prefix = doc_name .. "_" .. stamp

    -- 1. Export all vectors as DXF and SVG (flat inside pre-created imports\vcarve: zero os.execute / zero console flash)
    local geom = {}
    pcall(function() job:SelectAllVectors() end)
    local dxf_name = prefix .. "_vectors.dxf"
    local svg_name = prefix .. "_vectors.svg"
    local dxf_path = BD_IMPORTS_ROOT .. "\\" .. dxf_name
    local svg_path = BD_IMPORTS_ROOT .. "\\" .. svg_name
    local ok_dxf, res_dxf = pcall(function() return job:ExportSelectionToDxf(dxf_path) end)
    if ok_dxf and res_dxf then geom.dxf = dxf_name end
    local ok_svg, res_svg = pcall(function() return job:ExportSelectionToSvg(svg_path) end)
    if ok_svg and res_svg then geom.svg = svg_name end

    -- 2. Collect all toolpaths + tools + depths + feeds
    local ops = collect_toolpaths(in_mm)

    -- 3. Write standardized Bois D'Arc Design bridge manifest
    local manifest = {
        schema = "bois_darc_bridge_v1",
        source = "vcarve_pro",
        source_file = tostring(raw_name),
        doc_name = doc_name,
        units = "in",
        machine = "Cash",
        stock = {
            w = w_in,
            h = h_in,
            t = t_in,
            material = "pine",
            z_origin = "top",
            xy_origin = "front_left",
        },
        geometry = geom,
        setups = {
            {
                name = "VCarve Job",
                operations = ops,
            },
        },
    }

    local manifest_path = BD_IMPORTS_ROOT .. "\\" .. prefix .. "_manifest.json"
    local fh, err = io.open(manifest_path, "wb")
    if not fh then
        DisplayMessageBox("Could not write Bois D'Arc Design manifest:\n" .. tostring(err))
        return false
    end
    fh:write(json_encode(manifest))
    fh:close()

    -- 4. Notify BD local engine
    local ok_bd, bd_msg = notify_bd_engine(manifest_path, doc_name)
    DisplayMessageBox(
        "Sent '" .. doc_name .. "' to Bois D'Arc Design!\n\n" ..
        string.format("Stock: %.3f x %.3f x %.3f in\n", w_in, h_in, t_in) ..
        "Vectors exported: " .. ((geom.dxf and "DXF " or "") .. (geom.svg and "SVG" or "")) .. "\n" ..
        "Toolpaths exported: " .. tostring(#ops) .. "\n\n" ..
        bd_msg
    )
    return true
end
