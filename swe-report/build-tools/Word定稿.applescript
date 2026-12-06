on run argv
    set docPath to item 1 of argv
    set docName to item 2 of argv
    set pdfPath to item 3 of argv
    tell application "Microsoft Word"
        with timeout of 90 seconds
            try
                set deadline to (current date) + 60
                repeat until exists document docName
                    if (current date) > deadline then error "Word没有打开本次校样，请检查Word提示。"
                    delay 0.3
                end repeat
                set d to document docName
                if (count of tables of contents of d) is not 1 then error "未检测到唯一的Word自动目录"
                update table of contents 1 of d
                repaginate d
                update page numbers table of contents 1 of d
                save d
                save as d file name pdfPath file format format PDF add to recent files false
                close d saving no
            on error msg number errNo
                if exists document docName then close document docName saving no
                error msg number errNo
            end try
        end timeout
    end tell
end run
