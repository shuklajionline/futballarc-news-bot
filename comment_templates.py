# -*- coding: utf-8 -*-
"""Reply templates for phase 4 (comment replies). Used when Claude is off or fails.

TEMPLATES[lang][tone][kind] -> list of strings. Placeholders (all optional):
  {player}  player name from the post
  {status}  what the post says, e.g. "the Rashford move is official"   (lower-case start)
  {Status}  the same with a capital first letter
  {source}  outlet the post is based on (the latest one)
  {date}    date of that report, e.g. "31 Dec"
  {video}   the one link we are allowed to share (full video)

Rules for anyone editing: 1-2 short sentences, no hashtags, no links except {video},
no @mentions, no fees/dates/claims that are not in the placeholders, no em dashes.
Kinds: question, unknown (asked for a detail nobody has reported), video, debate,
praise, disagreement, recheck (says the post is wrong and points to a newer report), joke.
"""

VIDEO_URL = 'https://youtu.be/KnlzDm3eXCc'

# how each label reads inside a reply
STATUS = {
    'en': {'OFFICIAL': 'the {player} move is official',
           'RUMOUR': 'the {player} link is still only a rumour',
           'DEAL NOT DONE': 'there are talks over {player} but the deal is not done yet',
           'FAKE': 'the {player} story has been denied'},
    'hi': {'OFFICIAL': '{player} wali deal official hai',
           'RUMOUR': '{player} wali khabar abhi sirf rumour hai',
           'DEAL NOT DONE': '{player} ki baat chal rahi hai, deal abhi done nahi hai',
           'FAKE': '{player} wali story deny ho chuki hai'},
    'es': {'OFFICIAL': 'el fichaje de {player} es oficial',
           'RUMOUR': 'lo de {player} sigue siendo solo un rumor',
           'DEAL NOT DONE': 'hay negociaciones por {player}, pero no está cerrado',
           'FAKE': 'lo de {player} ha sido desmentido'},
}

ES_MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']

TEMPLATES = {
    # ------------------------------------------------------------------ English
    'en': {
        'friendly': {
            'question': [
                "{Status}. That's from {source}, {date}.",
                "Good question! Right now {status}, going by {source} on {date}.",
                "As of {date}, {source} says {status}.",
                "Latest we have: {status} ({source}, {date}).",
                "Short answer: {status}. Our source is {source} from {date}.",
                "{source} reported on {date} that {status}. Nothing newer than that yet.",
            ],
            'unknown': [
                "Nothing on that in the reports yet. We'll update as soon as there's news.",
                "No word on that so far, the {source} report from {date} doesn't say. We'll post when it's out.",
                "Good one, but that hasn't been reported yet. We'll share it when it is.",
                "Honestly, no outlet has said that yet. We'll update when they do.",
                "Not in any report so far. Keep an eye on the page, we'll post it when it lands.",
                "That detail isn't out yet. Once a reliable outlet has it, we'll update.",
            ],
            'video': [
                "Full video's here: {video}",
                "Here you go: {video}",
                "The full video is on YouTube: {video}",
                "Sure! Watch it here: {video}",
                "Full one's up on our channel: {video}",
                "Got you, here's the full video: {video}",
            ],
            'debate': [
                "Fair point, it could go either way.",
                "Interesting take! What would you do instead?",
                "Love the debate here. Time will tell on this one.",
                "Can see why you think that. Let's see how it plays out.",
                "Bold call! Would you still say that in six months?",
                "That's a shout. Who else do you reckon fits better?",
            ],
            'praise': [
                "Thanks a lot, really means a lot!",
                "Appreciate you! More coming tonight.",
                "Thank you! Glad you're enjoying it.",
                "Cheers, really appreciate the support.",
                "That's kind, thanks for being here!",
                "Thanks! Stick around, plenty more transfer news coming.",
            ],
            'disagreement': [
                "Fair to question it. We went with {source} on {date}, and as of then {status}.",
                "Totally get it. Our post is based on {source} from {date}.",
                "Understood. As of {date}, {source} reported that {status}.",
                "We hear you. The source here is {source}, {date}, and we'll update if that changes.",
                "No worries, here's what we're going on: {source}, {date}.",
                "Thanks for flagging. It's based on the {source} report from {date}.",
            ],
            'recheck': [
                "Thanks for the heads up! We based this on {source}, {date}, and we'll check the newer report.",
                "Appreciate it. Our post follows {source} from {date}, we'll take a look at the update.",
                "Good catch if that's new. We'll recheck it against the {date} report from {source}.",
                "Thanks! We went with {source} on {date}, we'll look into the latest.",
                "Noted, we'll compare it with the {source} report from {date}.",
                "Cheers for sharing. We'll recheck, this post is based on {source}, {date}.",
            ],
            'joke': [
                "Haha, you're not wrong 😂",
                "😂😂",
                "This comment section never disappoints 😄",
                "Ha! Love it.",
                "😂 fair enough",
                "You made us laugh with that one 😄",
            ],
        },
        'banter': {
            'question': [
                "{Status}. Straight from {source}, {date} 👀",
                "Here's the tea: {status}. Source is {source}, {date}.",
                "Going by {source} on {date}, {status}. That's all we've got for now.",
                "Quick one: {status} ({source}, {date}). Anything else is noise.",
                "{source} on {date}: {status}. We're not making stuff up 😅",
                "Latest from {source} ({date}) says {status}. Watch this space.",
            ],
            'unknown': [
                "Nobody's got that yet, not even the ITK crowd 😅 We'll update when there's news.",
                "That's the big question, no report on it yet. We'll post it when it drops.",
                "No outlet has that one yet. You'll see it here when they do.",
                "We wish we knew! Nothing reported so far, we'll update.",
                "Not out yet, mate. The moment it's reported, it's on the page.",
                "That bit's still a mystery. We'll share it once someone reliable has it.",
            ],
            'video': [
                "Full video right here: {video} 🍿",
                "Say less: {video}",
                "Grab the popcorn, full video's here: {video}",
                "You asked, we deliver: {video}",
                "Full thing's on YouTube: {video}",
                "Here it is, enjoy: {video}",
            ],
            'debate': [
                "Spicy take 🌶️ Who's with them?",
                "Big if true 😅 Let's see how it ages.",
                "You might be onto something there.",
                "Brave call! Screenshotting this for later 📸",
                "The comments are split on this one. Which side are you on, really?",
                "Not gonna lie, that's a fair shout.",
            ],
            'praise': [
                "You're a legend, thanks! 🙌",
                "Appreciate it! Plenty more where that came from.",
                "Cheers! Glad the news hits right.",
                "Thanks for rolling with us 🔥",
                "That's the spirit, thank you!",
                "Much love! More transfer chaos coming soon.",
            ],
            'disagreement': [
                "Fair enough to doubt it. We're going off {source}, {date}.",
                "We get the scepticism 😅 Source here is {source} from {date}.",
                "As of {date}, {source} says {status}. We'll update if that flips.",
                "Nothing made up here, it's {source}, {date}. Happy to update if it changes.",
                "Doubt is healthy in transfer season. Our source is {source} ({date}).",
                "All good! The post follows the {source} report from {date}.",
            ],
            'recheck': [
                "Ooh, if there's something newer we'll check it. This one's from {source}, {date}.",
                "Cheers for the tip! We'll recheck against {source}, {date}.",
                "Good shout, we'll look into it. Our post is based on {source} from {date}.",
                "Noted 👀 We'll compare it with the {date} report from {source}.",
                "Thanks! Taking another look, this post follows {source}, {date}.",
                "Appreciate it, we'll dig into the latest. Current source is {source}, {date}.",
            ],
            'joke': [
                "😂😂😂",
                "Stop it 😂",
                "The comment section is undefeated 😂",
                "Not you cooking in the comments 😄",
                "We felt that one 😂",
                "Haha, top comment that.",
            ],
        },
        'neutral': {
            'question': [
                "{Status}, according to {source} on {date}.",
                "Current status: {status} ({source}, {date}).",
                "As of {date}, {status}. Source: {source}.",
                "{source} reported on {date} that {status}.",
                "Based on {source} ({date}), {status}.",
                "The latest report we have is from {source}, {date}: {status}.",
            ],
            'unknown': [
                "That has not been reported yet. We will update when there is news.",
                "No outlet has reported that so far. We will post an update if it changes.",
                "There is no information on that in the current reports.",
                "That detail is not available yet. We will update the page when it is.",
                "Not reported so far. We will share it once a reliable outlet does.",
                "The {source} report from {date} does not include that. We will update when it is reported.",
            ],
            'video': [
                "Full video: {video}",
                "The full video is here: {video}",
                "You can watch the full video here: {video}",
                "Full video on YouTube: {video}",
                "Here is the full video: {video}",
                "The complete video is available here: {video}",
            ],
            'debate': [
                "Thanks for sharing your view.",
                "Noted. It will be interesting to see how it goes.",
                "A fair point. What would you prefer to happen?",
                "Thanks for the input. Opinions are split on this one.",
                "Good point. Time will tell.",
                "Interesting view, thanks for commenting.",
            ],
            'praise': [
                "Thank you.",
                "Thanks for the support.",
                "Thank you, glad it was useful.",
                "Appreciated, thanks.",
                "Thanks for following.",
                "Thank you for the kind words.",
            ],
            'disagreement': [
                "This post is based on {source}, {date}.",
                "As of {date}, {source} reported that {status}.",
                "Our source is {source} ({date}). We will update if that changes.",
                "Understood. The post follows the {source} report from {date}.",
                "Thanks for the comment. Source: {source}, {date}.",
                "The information comes from {source} on {date}.",
            ],
            'recheck': [
                "Thanks. This post is based on {source}, {date}, and we will recheck it.",
                "Noted. We will compare it with the {source} report from {date}.",
                "Thanks for the update. We will review it against {source}, {date}.",
                "We will take another look. The current source is {source}, {date}.",
                "Thank you, we will recheck. This post follows {source} ({date}).",
                "Noted for review. Our source is {source} from {date}.",
            ],
            'joke': [
                "😄",
                "Ha, noted.",
                "😂",
                "Thanks for the laugh.",
                "Good one.",
                "Fair enough 😄",
            ],
        },
    },
    # ------------------------------------------------------------------ Hindi / Hinglish (romanised)
    'hi': {
        'friendly': {
            'question': [
                "Abhi tak {status}, {source} ke hisaab se ({date}).",
                "{source} ne {date} ko bataya ki {status}.",
                "Latest update: {status}. Source {source}, {date}.",
            ],
            'unknown': [
                "Is baare mein abhi koi report nahi hai. News aate hi update karenge.",
                "Abhi tak kisi outlet ne ye nahi bataya. Jaise hi aayega, post karenge.",
                "Ye detail abhi bahar nahi aayi hai bhai. Update milte hi batayenge.",
            ],
            'video': [
                "Full video yahan hai: {video}",
                "Ye lo full video: {video}",
                "YouTube pe poora video hai: {video}",
            ],
            'debate': [
                "Sahi point hai, dekhte hain aage kya hota hai.",
                "Interesting soch hai! Aapke hisaab se aur kaun fit hoga?",
                "Debate mast chal raha hai. Time batayega.",
            ],
            'praise': [
                "Thank you bhai, bahut shukriya!",
                "Shukriya! Aur updates aa rahe hain.",
                "Support ke liye thanks, aise hi saath rehna!",
            ],
            'disagreement': [
                "Samajh sakte hain. Humne {source} ki {date} wali report li hai.",
                "Sawal uthana theek hai. {date} tak {source} ke hisaab se {status}.",
                "Aapki baat sun li. Post {source} ({date}) pe based hai, kuch badla toh update karenge.",
            ],
            'recheck': [
                "Batane ke liye thanks! Post {source} ({date}) pe based hai, nayi report check karenge.",
                "Noted bhai, {source} ki {date} wali report se compare karke dekhenge.",
                "Thanks! Hum ise dobara check karenge, abhi ka source {source}, {date} hai.",
            ],
            'joke': [
                "Haha sahi pakde hain 😂",
                "😂😂 kya baat hai",
                "Comment section aaj mast hai 😄",
            ],
        },
        'banter': {
            'question': [
                "Seedhi baat: {status}. Source {source}, {date} 👀",
                "{source} ({date}) ke hisaab se {status}. Baaki sab hawa hai.",
                "Abhi ka scene ye hai: {status} ({source}, {date}).",
            ],
            'unknown': [
                "Ye toh sabko jaanna hai 😅 Abhi tak koi report nahi, aate hi daalenge.",
                "Is pe abhi sab chup hain. News aayi toh sabse pehle yahin milegi.",
                "Abhi ye kisi ko nahi pata bhai. Report aate hi update.",
            ],
            'video': [
                "Popcorn ready rakho, full video yahan: {video} 🍿",
                "Lo bhai, full video: {video}",
                "Poora video YouTube pe: {video}",
            ],
            'debate': [
                "Tagda take hai 🌶️ Kaun kaun agree karta hai?",
                "Bold call bhai! Screenshot le liya 📸",
                "Baat mein dum hai, dekhte hain kya hota hai.",
            ],
            'praise': [
                "Legend ho aap, thanks! 🙌",
                "Shukriya bhai, aur masala aa raha hai 🔥",
                "Pyaar ke liye thanks, saath bane raho!",
            ],
            'disagreement': [
                "Doubt karna banta hai 😅 Humara source {source}, {date} hai.",
                "Kuch bhi banaya nahi hai bhai, {source} ki {date} wali report hai.",
                "{date} tak {source} ke hisaab se {status}. Badla toh update karenge.",
            ],
            'recheck': [
                "Tip ke liye thanks! {source} ({date}) se mila ke dobara dekhenge.",
                "Noted 👀 Nayi report check karenge, abhi ka source {source}, {date} hai.",
                "Sahi pakda, hum dekhte hain. Post {source} ({date}) pe based hai.",
            ],
            'joke': [
                "😂😂😂",
                "Bas karo bhai 😂",
                "Comment section undefeated hai 😂",
            ],
        },
        'neutral': {
            'question': [
                "{source} ({date}) ke mutabik {status}.",
                "Abhi ki sthiti: {status}. Source: {source}, {date}.",
                "{date} ki report ({source}) ke hisaab se {status}.",
            ],
            'unknown': [
                "Iski abhi koi report nahi hai. News aane par update karenge.",
                "Ye jaankari abhi uplabdh nahi hai.",
                "Abhi tak report nahi hua hai. Update hone par post karenge.",
            ],
            'video': [
                "Full video: {video}",
                "Poora video yahan dekhein: {video}",
                "Video link: {video}",
            ],
            'debate': [
                "Aapki raay ke liye dhanyavad.",
                "Achha point hai. Dekhte hain aage kya hota hai.",
                "Shukriya. Is pe raay bati hui hai.",
            ],
            'praise': [
                "Dhanyavad.",
                "Support ke liye shukriya.",
                "Thank you, khushi hui ki pasand aaya.",
            ],
            'disagreement': [
                "Ye post {source}, {date} pe based hai.",
                "{date} tak {source} ke mutabik {status}.",
                "Humara source {source} ({date}) hai. Badlav hone par update karenge.",
            ],
            'recheck': [
                "Dhanyavad. Post {source}, {date} pe based hai, hum dobara check karenge.",
                "Noted. {source} ki {date} wali report se milakar dekhenge.",
                "Hum ise review karenge. Abhi ka source {source}, {date} hai.",
            ],
            'joke': [
                "😄",
                "Haha, noted.",
                "😂",
            ],
        },
    },
    # ------------------------------------------------------------------ Spanish
    'es': {
        'friendly': {
            'question': [
                "Por ahora {status}, según {source} ({date}).",
                "{source} informó el {date} que {status}.",
                "Lo último que tenemos: {status}. Fuente: {source}, {date}.",
            ],
            'unknown': [
                "De eso todavía no hay nada en los reportes. Actualizaremos cuando haya noticias.",
                "Ningún medio lo ha dicho aún. Lo publicaremos en cuanto salga.",
                "Ese dato todavía no ha salido. En cuanto lo tenga un medio fiable, lo contamos.",
            ],
            'video': [
                "Aquí tienes el video completo: {video}",
                "El video completo está en YouTube: {video}",
                "¡Claro! Míralo aquí: {video}",
            ],
            'debate': [
                "Buen punto, puede pasar cualquier cosa.",
                "Interesante. ¿Y tú qué harías?",
                "Qué buen debate. El tiempo dirá.",
            ],
            'praise': [
                "¡Muchas gracias!",
                "¡Gracias por el apoyo, vienen más noticias!",
                "Te lo agradecemos mucho, ¡gracias por estar aquí!",
            ],
            'disagreement': [
                "Entendemos la duda. Nos basamos en {source}, {date}.",
                "Es válido cuestionarlo. Al {date}, según {source}, {status}.",
                "Te escuchamos. La fuente es {source} ({date}); si cambia algo, actualizamos.",
            ],
            'recheck': [
                "¡Gracias por avisar! Nos basamos en {source} ({date}) y revisaremos lo nuevo.",
                "Lo revisamos. Este post sigue a {source} del {date}.",
                "Gracias, lo comparamos con el reporte de {source} del {date}.",
            ],
            'joke': [
                "Jajaja, no te falta razón 😂",
                "😂😂",
                "Los comentarios hoy están buenísimos 😄",
            ],
        },
        'banter': {
            'question': [
                "Te lo resumo: {status}. Fuente {source}, {date} 👀",
                "Según {source} ({date}), {status}. Lo demás es humo.",
                "Así está la cosa: {status} ({source}, {date}).",
            ],
            'unknown': [
                "¡Eso quisiéramos saber todos! 😅 Aún no hay reportes, lo subimos en cuanto salga.",
                "Nadie lo ha publicado todavía. Cuando salga, lo verás aquí.",
                "Todavía es un misterio. Actualizamos en cuanto haya algo fiable.",
            ],
            'video': [
                "Prepara las palomitas, video completo aquí: {video} 🍿",
                "Dicho y hecho: {video}",
                "Todo el video en YouTube: {video}",
            ],
            'debate': [
                "Opinión picante 🌶️ ¿Quién está de acuerdo?",
                "¡Valiente! Guardamos captura para después 📸",
                "Puede que tengas razón, ya veremos.",
            ],
            'praise': [
                "¡Eres un crack, gracias! 🙌",
                "¡Gracias! Se vienen más bombazos 🔥",
                "Mil gracias por seguirnos, ¡quédate!",
            ],
            'disagreement': [
                "Dudar es sano en el mercado 😅 Nuestra fuente es {source}, {date}.",
                "Nada inventado, es el reporte de {source} del {date}.",
                "Al {date}, según {source}, {status}. Si cambia, actualizamos.",
            ],
            'recheck': [
                "¡Gracias por el dato! Lo revisamos contra {source} ({date}).",
                "Anotado 👀 Miramos lo nuevo; ahora mismo la fuente es {source}, {date}.",
                "Buena, lo revisamos. El post se basa en {source} del {date}.",
            ],
            'joke': [
                "😂😂😂",
                "Jajaja para 😂",
                "Los comentarios nunca fallan 😂",
            ],
        },
        'neutral': {
            'question': [
                "Según {source} ({date}), {status}.",
                "Situación actual: {status}. Fuente: {source}, {date}.",
                "Al {date}, {status}, según {source}.",
            ],
            'unknown': [
                "Eso no se ha publicado todavía. Actualizaremos cuando haya noticias.",
                "No hay información sobre eso en los reportes actuales.",
                "Ese dato aún no está disponible. Lo publicaremos cuando lo esté.",
            ],
            'video': [
                "Video completo: {video}",
                "Puedes ver el video completo aquí: {video}",
                "El video completo está disponible aquí: {video}",
            ],
            'debate': [
                "Gracias por compartir tu opinión.",
                "Buen punto. Veremos cómo termina.",
                "Gracias. Las opiniones están divididas.",
            ],
            'praise': [
                "Gracias.",
                "Gracias por el apoyo.",
                "Gracias, nos alegra que te sirva.",
            ],
            'disagreement': [
                "Este post se basa en {source}, {date}.",
                "Al {date}, {source} informó que {status}.",
                "Nuestra fuente es {source} ({date}). Actualizaremos si cambia.",
            ],
            'recheck': [
                "Gracias. El post se basa en {source}, {date}; lo revisaremos.",
                "Anotado. Lo compararemos con el reporte de {source} del {date}.",
                "Lo revisaremos. La fuente actual es {source}, {date}.",
            ],
            'joke': [
                "😄",
                "Jaja, anotado.",
                "😂",
            ],
        },
    },
}

KINDS = ('question', 'unknown', 'video', 'debate', 'praise', 'disagreement', 'recheck', 'joke')
TONES = ('friendly', 'banter', 'neutral')
LANGS = ('en', 'hi', 'es')
