local M = {}

local agents = { codex = true, pi = true, claude = true, dsclaude = true, opencode = true }
local agent_packages = {
    "/node_modules/@openai/codex/",
    "/node_modules/@anthropic-ai/claude-code/",
    "/node_modules/opencode-ai/",
    "/pi-coding-agent/",
}

local function run(command)
    local ok, process = pcall(vim.system, command, { text = true })
    if ok then
        return process:wait(1000)
    end
end

local function file_reference(launch_directory, visual)
    local file = vim.api.nvim_buf_get_name(0)
    if vim.bo.buftype ~= "" or file == "" or file:find("%c") then
        vim.notify("Open a named file to copy a file reference", vim.log.levels.WARN)
        return
    end

    local path = vim.fs.relpath(launch_directory, file) or file
    if not visual then
        return path .. " "
    end

    local anchor = vim.fn.line("v")
    local cursor = vim.fn.line(".")
    local first = math.min(anchor, cursor)
    local last = math.max(anchor, cursor)
    local lines = first == last and tostring(first) or (first .. "-" .. last)
    return path .. ":" .. lines .. " "
end

local function is_agent(pane)
    if agents[pane.command] then
        return true
    end
    if (pane.command ~= "node" and pane.command ~= "bun") or pane.tty == "" then
        return false
    end

    -- Some launchers exec a runtime. Inspect only processes in the pane's foreground group.
    local result = run({ "/bin/ps", "-ww", "-t", vim.fs.basename(pane.tty), "-o", "pgid=,tpgid=,args=" })
    if not result or result.code ~= 0 then
        return false
    end
    for _, line in ipairs(vim.split(result.stdout, "\n", { trimempty = true })) do
        local group, foreground, arguments = line:match("^%s*(%d+)%s+(%d+)%s+(.+)$")
        if group and group == foreground then
            local invocation = vim.trim(arguments)
            if agents[invocation] then
                return true
            end
            local executable, script = invocation:match("^(%S+)%s+(%S+)")
            if executable and vim.fs.basename(executable) == pane.command then
                local entry = vim.uv.fs_realpath(script) or script
                for _, package in ipairs(agent_packages) do
                    if entry:find(package, 1, true) then
                        return true
                    end
                end
            end
        end
    end
    return false
end

local function right_pane(source_id)
    if not source_id then
        return
    end
    local fields = {
        "pane_id", "pane_left", "pane_top", "pane_width", "pane_height",
        "pane_current_command", "pane_tty", "pane_dead", "window_zoomed_flag",
    }
    local format = "#{" .. table.concat(fields, "}\t#{") .. "}"
    local result = run({ "tmux", "list-panes", "-t", source_id, "-F", format })
    if not result or result.code ~= 0 then
        return
    end

    local panes = {}
    local source
    for _, line in ipairs(vim.split(result.stdout, "\n", { trimempty = true })) do
        local id, left, top, width, height, command, tty, dead, zoomed = unpack(vim.split(line, "\t"))
        local pane = {
            id = id,
            left = tonumber(left),
            top = tonumber(top),
            width = tonumber(width),
            height = tonumber(height),
            command = command,
            tty = tty,
            dead = dead == "1",
        }
        if zoomed ~= "0" or not (pane.left and pane.top and pane.width and pane.height) then
            return
        end
        if id == source_id then
            source = pane
        end
        panes[#panes + 1] = pane
    end
    if not source then
        return
    end

    local neighbor
    local overlap = 0
    for _, pane in ipairs(panes) do
        if pane.left == source.left + source.width + 1 then
            local shared_height = math.min(source.top + source.height, pane.top + pane.height)
                - math.max(source.top, pane.top)
            if shared_height > overlap or (shared_height == overlap and neighbor and pane.top < neighbor.top) then
                neighbor = pane
                overlap = shared_height
            end
        end
    end
    return neighbor
end

local function copy_to_tmux(reference)
    local target = right_pane(vim.env.TMUX_PANE)
    local copied_message = "File reference copied"
    local command = {
        "tmux", "set-buffer", "--", reference,
        ";", "display-message", "-p", copied_message,
    }
    if target and not target.dead and is_agent(target) then
        -- One tmux command list keeps another copy from replacing the buffer before paste.
        vim.list_extend(command, {
            ";", "paste-buffer", "-p", "-t", target.id,
            ";", "select-pane", "-t", target.id,
            ";", "select-window", "-t", target.id,
        })
    end
    local result = run(command)
    if not result or result.code ~= 0 then
        vim.notify("Could not complete file reference handoff in tmux", vim.log.levels.ERROR)
    end
    -- Copy can succeed even if the agent pane disappears before paste.
    return result ~= nil and result.stdout == copied_message .. "\n"
end

function M.setup()
    local launch_directory = vim.fn.getcwd()
    vim.keymap.set({ "n", "x" }, "<leader>a", function()
        local visual = vim.fn.mode() ~= "n"
        local reference = file_reference(launch_directory, visual)
        if not reference then
            return
        end

        local copied
        if vim.env.TMUX then
            copied = copy_to_tmux(reference)
        elseif vim.fn.has("mac") == 1 then
            copied = vim.fn.setreg("+", reference, "v") == 0 and vim.fn.getreg("+") == reference
            if not copied then
                vim.notify("Could not copy file reference to the clipboard", vim.log.levels.ERROR)
            end
        end
        if copied and visual then
            vim.cmd.normal({ bang = true, args = { "\027" } })
        end
    end, { desc = "Copy file reference for agent" })
end

return M
