"""Guided "I don't know where to start" flow for the Get Help assistant.

The help widget (account/templates/account/base.html) is free-text chat
backed by an AI endpoint, plus quick-question chips. This module powers a
deterministic alternative for visitors who don't know what to ask: three
tappable questions (goal -> branch question -> learning style) that end in
one concrete starting-point suggestion.

Everything here is data + a pure decision function so the whole tree can be
unit-tested without a browser. The widget fetches the tree with GET
/help-chat/guide/ and posts the collected answers back to the same URL;
`suggestion_for` maps the answers to a suggestion id.

Facts baked into the copy (verified against the live code):
- Placement test: free, public, no account (/placement-test/).
- Learning materials, Panda Teacher, Treasure Hunt and the Famous Spots &
  Food Map need the base subscription ($15/year).
- AI Conversation Practice: base plan includes 10 sessions/month; Plus
  ($4.99/month on top of the base) raises it to 50/month.
- Chinese history section: Levels 2-3, part of Plus; one preview lesson is
  open with the base plan.
- Tutoring is booked per session on the public tutoring page (/course/).
- The free BoPoMoFo chart is a public lead magnet (/free-bopomofo-chart/).
"""

GUIDE_INTRO = (
    "No problem — let's find your starting point! 🐼 "
    "I'll ask you three quick questions."
)

# Question tree. Each option leads either to another question id or, from the
# final "style" question, to None (answers complete -> resolve suggestion).
GUIDE_TREE = {
    'start': 'goal',
    'questions': {
        'goal': {
            'text': 'Why do you want to learn Chinese?',
            'options': [
                {'value': 'travel', 'label': '✈️ Travel', 'next': 'trip'},
                {'value': 'work', 'label': '💼 Work or business', 'next': 'level'},
                {'value': 'family', 'label': '🏠 Family & heritage', 'next': 'level'},
                {'value': 'culture', 'label': '🏮 Culture & history', 'next': 'interest'},
                {'value': 'fun', 'label': '🎈 Just for fun', 'next': 'level'},
            ],
        },
        'trip': {
            'text': 'What do you most want to do on your trip?',
            'options': [
                {'value': 'speak', 'label': '🗣️ Chat with local people', 'next': 'style'},
                {'value': 'getby', 'label': '🧭 Get by — signs, menus, directions', 'next': 'style'},
                {'value': 'explore', 'label': '🏯 Explore sights & culture', 'next': 'style'},
            ],
        },
        'level': {
            'text': 'How much Chinese do you know so far?',
            'options': [
                {'value': 'beginner', 'label': '🌱 Complete beginner', 'next': 'style'},
                {'value': 'little', 'label': '🌿 I know a little', 'next': 'style'},
                {'value': 'converse', 'label': '🌳 I can hold a conversation', 'next': 'style'},
            ],
        },
        'interest': {
            'text': 'What pulls you in most?',
            'options': [
                {'value': 'stories', 'label': '📜 Stories from Chinese history', 'next': 'style'},
                {'value': 'everyday', 'label': '🥟 Everyday culture & customs', 'next': 'style'},
                {'value': 'language', 'label': '🔤 Idioms & the language itself', 'next': 'style'},
            ],
        },
        'style': {
            'text': 'How do you like to learn?',
            'options': [
                {'value': 'videos', 'label': '🎬 Short videos', 'next': None},
                {'value': 'games', 'label': '🎮 Games & play', 'next': None},
                {'value': 'talking', 'label': '💬 Talking practice', 'next': None},
                {'value': 'steps', 'label': '📚 Step-by-step lessons', 'next': None},
            ],
        },
    },
}

# Which second question each goal branches to.
BRANCH_QUESTION = {
    'travel': 'trip',
    'work': 'level',
    'family': 'level',
    'culture': 'interest',
    'fun': 'level',
}

# Suggestion copy. 'body' is the full panda message (markdown, rendered by
# the widget); 'short' is the one-line version used as a runner-up.
SUGGESTIONS = {
    'placement': {
        'body': (
            "Here's where I'd start: **the free placement test**. You already know a little "
            "Chinese, and the test pinpoints your exact level in a few minutes — no account "
            "needed. Then you'll know whether Level 1, 2 or 3 fits you.\n\n"
            "👉 [Take the placement test](/placement-test/)\n\n"
            "After that, [create a free account](/register/) and subscribe to the base plan "
            "($15/year) to unlock the learning materials at your level."
        ),
        'short': "**the free placement test** — [find your level in a few minutes](/placement-test/), no account needed.",
    },
    'materials': {
        'body': (
            "Here's where I'd start: **the Level 1 learning materials**. They build your "
            "foundation step by step — vocabulary and pronunciation first, with BoPoMoFo "
            "(ㄅㄆㄇㄈ) and Pinyin on every word, then sentences and Chinese expressions.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) to unlock the materials. You can preview what's inside on our "
            "[learning page](/learn-traditional-chinese-online/)."
        ),
        'short': "**the Level 1 learning materials** — step-by-step vocabulary and pronunciation; [see what's inside](/learn-traditional-chinese-online/).",
    },
    'materials_advanced': {
        'body': (
            "Here's where I'd start: **the Level 2–3 learning materials**. Since you can "
            "already hold a conversation, you'll keep building vocabulary, sentences and "
            "expressions — and Levels 2–3 add general Chinese culture along the way.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) to unlock the materials. Not sure whether Level 2 or 3 fits? "
            "The [free placement test](/placement-test/) will tell you."
        ),
        'short': "**the Level 2–3 learning materials** — keep building on what you know; [see what's inside](/learn-traditional-chinese-online/).",
    },
    'panda_teacher': {
        'body': (
            "Here's where I'd start: **Panda Teacher video classes** 🎬 Each class is a "
            "video of about a minute that teaches a small set of words, sentences or "
            "expressions on a topic you pick, and ends with a quiz on exactly what it "
            "taught. When you've got it, tap “I've got this” and your next class moves on "
            "to new content.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) — Panda Teacher is on your student dashboard."
        ),
        'short': "**Panda Teacher video classes** — one-minute video lessons with a quiz, on your dashboard after you [subscribe](/register/).",
    },
    'treasure_hunt': {
        'body': (
            "Here's where I'd start: **Treasure Hunt Adventure** 🗺️ Travel a board map "
            "through six famous stops — the Great Wall, the Forbidden City and more — "
            "solving vocabulary, pronunciation, conversation and idiom challenges to "
            "collect treasures and open the Panda Treasure Chest.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) — Treasure Hunt is on your student dashboard at every level."
        ),
        'short': "**Treasure Hunt Adventure** — learn by playing across a map of famous places; on your dashboard after you [subscribe](/register/).",
    },
    'ai_conversation': {
        'body': (
            "Here's where I'd start: **AI Conversation Practice** 💬 Chat with an AI "
            "partner in Chinese on everyday topics at your level, any time you like — a "
            "friendly way to build speaking confidence before real conversations.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year), which includes 10 AI conversation sessions a month. The Plus "
            "plan ($4.99/month on top of the base plan) raises that to 50 a month."
        ),
        'short': "**AI Conversation Practice** — chat in Chinese at your level; included with the [base subscription](/register/).",
    },
    'history': {
        'body': (
            "Here's where I'd start: **the Chinese history section** 🎬 Short animated "
            "lessons bring China's dynasties and famous stories to life, with English "
            "subtitles.\n\n"
            "One thing to know: the history section is for Level 2–3 learners and is part "
            "of the Plus plan ($4.99/month on top of the base subscription, $15/year). One "
            "preview lesson is open with the base plan, so you can try the style first.\n\n"
            "👉 First step: [create a free account](/register/) and subscribe to the base "
            "plan to get started."
        ),
        'short': "**the Chinese history section** — animated dynasty stories with English subtitles; part of [Plus](/subscription/stripe/upgrade-plus/).",
    },
    'culture_insights': {
        'body': (
            "Here's where I'd start: **Cultural Insights** 🏮 These short lessons explore "
            "everyday Chinese culture and customs alongside the language, so you understand "
            "not just what to say, but why people say it.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) — Cultural Insights are part of the learning materials on your "
            "dashboard."
        ),
        'short': "**Cultural Insights** — short lessons on everyday culture and customs, in the [learning materials](/learn-traditional-chinese-online/).",
    },
    'famous_spots': {
        'body': (
            "Here's where I'd start: **the Famous Spots & Food Map** 🗺️ Explore famous "
            "places and foods on a map of China — each stop teaches the place and food "
            "words with BoPoMoFo and Pinyin, shows real photos, and ends with a quick "
            "quiz.\n\n"
            "👉 First step: [create a free account](/register/), then subscribe to the base "
            "plan ($15/year) — the map is on your student dashboard."
        ),
        'short': "**the Famous Spots & Food Map** — place and food words at famous stops, on your dashboard after you [subscribe](/register/).",
    },
    'tutoring': {
        'body': (
            "Here's where I'd start: **1-on-1 tutoring** 👩‍🏫 Book online sessions with "
            "our teachers and learn with personal guidance and feedback, at times that "
            "suit you. Tutoring is booked per session.\n\n"
            "👉 [See the tutoring page](/course/) to meet the teachers and check times."
        ),
        'short': "**1-on-1 tutoring** — book a session with a teacher on the [tutoring page](/course/).",
    },
    'bopomofo': {
        'body': (
            "Here's where I'd start: **the free BoPoMoFo chart**. BoPoMoFo (ㄅㄆㄇㄈ, "
            "Bōpōmōfō) is the pronunciation system used with Traditional Chinese — learning "
            "its symbols early makes every word on PandaSpeak easier to read aloud.\n\n"
            "👉 [Get the free BoPoMoFo chart](/free-bopomofo-chart/) — no account needed. "
            "When you're ready, [create a free account](/register/) to start the lessons."
        ),
        'short': "**the free BoPoMoFo chart** — [learn the pronunciation symbols](/free-bopomofo-chart/), no account needed.",
    },
}

_STYLE_PICK = {
    'videos': 'panda_teacher',
    'games': 'treasure_hunt',
    'talking': 'ai_conversation',
    'steps': 'materials',
}


def guide_tree_payload():
    """The question tree as JSON-able data for the widget."""
    return {'intro': GUIDE_INTRO, 'start': GUIDE_TREE['start'],
            'questions': GUIDE_TREE['questions']}


def validate_answers(answers):
    """Check raw answers from the widget; return a cleaned dict or raise ValueError."""
    if not isinstance(answers, dict):
        raise ValueError('answers must be an object')
    questions = GUIDE_TREE['questions']

    def _allowed(question_id):
        return {option['value'] for option in questions[question_id]['options']}

    goal = answers.get('goal')
    if goal not in BRANCH_QUESTION:
        raise ValueError('unknown goal')
    branch = BRANCH_QUESTION[goal]
    cleaned = {'goal': goal}
    if answers.get(branch) not in _allowed(branch):
        raise ValueError('unknown %s answer' % branch)
    cleaned[branch] = answers[branch]
    if answers.get('style') not in _allowed('style'):
        raise ValueError('unknown style answer')
    cleaned['style'] = answers['style']
    return cleaned


def suggestion_for(answers):
    """Map cleaned answers to (primary_suggestion_id, runner_up_id_or_None)."""
    goal = answers['goal']
    style = answers['style']

    if goal == 'culture':
        interest = answers['interest']
        if interest == 'stories':
            if style == 'games':
                return 'treasure_hunt', 'history'
            return 'history', 'culture_insights'
        if interest == 'everyday':
            if style == 'games':
                return 'treasure_hunt', 'culture_insights'
            if style == 'videos':
                return 'panda_teacher', 'culture_insights'
            return 'culture_insights', 'treasure_hunt'
        # interest == 'language'
        if style == 'videos':
            return 'panda_teacher', 'materials'
        if style == 'games':
            return 'treasure_hunt', 'materials'
        return 'materials', 'bopomofo'

    if goal == 'travel':
        trip = answers['trip']
        if trip == 'speak':
            if style == 'steps':
                return 'materials', 'ai_conversation'
            if style == 'games':
                return 'treasure_hunt', 'ai_conversation'
            if style == 'videos':
                return 'panda_teacher', 'ai_conversation'
            return 'ai_conversation', 'materials'
        if trip == 'getby':
            if style == 'talking':
                return 'ai_conversation', 'materials'
            if style == 'videos':
                return 'panda_teacher', 'materials'
            if style == 'games':
                return 'treasure_hunt', 'materials'
            return 'materials', 'panda_teacher'
        # trip == 'explore'
        if style == 'games':
            return 'treasure_hunt', 'famous_spots'
        if style == 'videos':
            return 'famous_spots', 'history'
        return 'famous_spots', 'culture_insights'

    # work / family / fun all branch on current level.
    level = answers['level']
    if level == 'little':
        # Level is genuinely unclear — the free placement test settles it.
        primary, runner = 'placement', _STYLE_PICK[style]
    elif level == 'converse':
        primary = {'videos': 'panda_teacher', 'games': 'treasure_hunt',
                   'talking': 'ai_conversation', 'steps': 'materials_advanced'}[style]
        runner = {'videos': 'history', 'games': 'famous_spots',
                  'talking': 'materials_advanced', 'steps': 'history'}[style]
    else:  # beginner
        primary = _STYLE_PICK[style]
        runner = {'videos': 'materials', 'games': 'materials',
                  'talking': 'materials', 'steps': 'bopomofo'}[style]
        if goal == 'fun' and style == 'steps':
            runner = 'treasure_hunt'
    if goal == 'work' and primary != 'placement':
        # Learners studying for work most often add a real teacher.
        runner = 'tutoring'
    return primary, runner


def suggestion_reply(answers):
    """Full markdown reply for cleaned answers: primary suggestion + runner-up."""
    primary, runner = suggestion_for(answers)
    reply = SUGGESTIONS[primary]['body']
    if runner and runner != primary:
        reply += '\n\nAlso worth a look: ' + SUGGESTIONS[runner]['short']
    return reply
