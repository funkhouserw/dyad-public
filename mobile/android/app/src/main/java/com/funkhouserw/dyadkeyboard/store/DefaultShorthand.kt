package com.funkhouserw.dyadkeyboard.store

object DefaultShorthand {
    val DEFAULT_SHORTHAND_TEXT: String = """
        # DyadKeyboard Shorthand Rules (EN / PT / DE)
        # Format: <shorthand><TAB><expansion>
        # English
        u	you
        r	are
        ur	your
        y	why
        k	okay
        thx	thanks
        ty	thank you
        pls	please
        plz	please
        np	no problem
        idk	I don't know
        imo	in my opinion
        imho	in my humble opinion
        tbh	to be honest
        brb	be right back
        omw	on my way
        btw	by the way
        fyi	for your information
        afaik	as far as I know
        msg	message
        tmrw	tomorrow
        bday	birthday
        rn	right now
        nvm	never mind
        wbu	what about you
        hbu	how about you
        # Portuguese
        vc	você
        vcs	vocês
        pq	porque
        tb	também
        tbm	também
        td	tudo
        tds	todos
        blz	beleza
        msg	mensagem
        obg	obrigado
        obgd	obrigada
        vdd	verdade
        abs	abraços
        pfv	por favor
        qdo	quando
        q	que
        n	não
        # German
        vllt	vielleicht
        mfg	mit freundlichen Grüßen
        lg	liebe Grüße
        vg	viele Grüße
        bsp	Beispiel
        zb	zum Beispiel
        bzw	beziehungsweise
        ca	circa
        evtl	eventuell
        ggf	gegebenenfalls
        usw	und so weiter
        hdgdl	hab dich ganz doll lieb
    """.trimIndent() + "\n"

    val DEFAULT_EXPANSIONS_TSV: String = """
        # Custom user expansions (<shorthand><TAB><expansion>)
        omw	on my way
        tbh	to be honest
        vc	você
        vllt	vielleicht
    """.trimIndent() + "\n"
}
