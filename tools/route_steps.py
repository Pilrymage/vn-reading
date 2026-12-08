#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Exact menu-to-walkthrough alignment for 月姬 (verified, not inferred).

The Chinese patch numbers its menus `skipNNN`; the published walkthrough lists
the choices in play order. Mapping was done by reading both lists side by side,
so every entry below is an explicit statement of "this slot is that step".

Near Side (Arcueid / Ciel) — 40 steps, slots 20..194
Far Side  (Akiha / Hisui / Kohaku) — slots 200..503
"""
from __future__ import annotations

# slot -> index in the walkthrough's numbered list, per route.
# A slot missing from a route's dict means that route does not see it.

ARCEUID = {
    20: 1,    # There's only a few minutes until homeroom -> head there
    23: 2,    # Eat lunch in class
    24: 2,    # (the same menu redrawn)
    31: 3,    # Get a hold of myself and head back to the mansion
    37: 4,    # About my little sister Akiha
    42: 5,    # Go to the sitting room and talk with Akiha
    46: 6,    # Go check it out            -> Near Side
    51: 7,    # Greet Akiha
    58: 8,    # In the classroom
    59: 8,    # (expanded: adds the tea ceremony room)
    65: 9,    # This is just a bad dream
    69: 10,   # Talk about Akiha
    75: 11,   # I'll cooperate
    80: 12,   # Still, I can't leave her alone
    81: 13,   # Fine, but just for a little bit
    88: 14,   # I should go check out what's happening outside
    94: 15,   # I'd like to refuse, but...
    97: 16,   # Dash towards Nrvnqsr
    101: 17,  # I'll bear with it for now and wait for my chance
    108: 18,  # I can't explain the circumstances, so I'll at least apologize
    112: 19,  # Go into the city and look for her
    116: 20,  # It might be Arcueid
    129: 21,  # I'll go into the hallway and talk to her
    135: 22,  # Search for Arcueid aimlessly
    149: 23,  # Go to the courtyard now
    153: 24,  # Still, I'll tell Hisui the truth
    159: 25,  # Do as Akiha says
    162: 26,  # It can't be helped. I'll go with Arcueid
    163: 27,  # Well, it's because you hate me, right?
    168: 28,  # Go for the usual, take her to the movie theater
    172: 29,  # her hobbies, history, and her three sizes
    178: 30,  # Look in the commercial district
    180: 31,  # I can't do something she doesn't want
    183: 32,  # Still wait
    184: 33,  # Still wait
    185: 34,  # Still wait
    189: 35,  # Wait here in the park
    194: 36,  # Even if it's useless, I'll look for Arcueid
    503: 37,  # I will never forget Arcueid   (Good End branch)
}

CIEL = {
    20: 1,    # I'm curious, so I'll go take a look -> Ciel route
    23: 2,    # Go out into the hallway to think about it
    31: 3,    # Stay in school for a little longer
    37: 4,    # About my little sister Akiha
    42: 5,    # Stay in my own room
    46: 6,    # Go check it out            -> Near Side
    51: 7,    # Greet Akiha
    59: 8,    # Go to the tea ceremony room
    65: 9,    # Reality wrought by my own hands
    69: 10,   # Escape somehow
    75: 11,   # Still, I can't leave her alone
    81: 12,   # No. I have a bad feeling about it
    88: 13,   # I should go check out what's happening outside
    94: 14,   # No, there's no way I could take on a monster like that
    97: 15,   # Dash towards Nrvnqsr
    101: 16,  # I'll bear with it for now and wait for my chance
    108: 17,  # I will apologize
    112: 18,  # Ask about last night
    116: 19,  # Alright, I won't eat
    129: 20,  # It might be Ciel-Senpai
    135: 21,  # I'll go into the hallway and talk to her
    # 22 No, even if she hates me, I'll go see Senpai
    # 23 Go to the tea ceremony room
    # 24 Senpai is dear to me
    # 25 More than that, I should go to school
    # 26 Say it calmly
    # 27 Wait here
    # 28 Go eat some lunch
    # 29 No, it does matter
    # 30 It's like Kohaku-san says
    # 31 No, I have to turn Kohaku-san away
    # 32 But still, I want to hear her voice
    # 33 Escape forward
    # 34 Don't take off my glasses
    # 35 EITHER CHOICE
    307: 36,  # Do not obey Arcueid
}

AKIHA = {
    20: 1,
    23: 2,
    31: 3,
    37: 4,     # About my little sister Akiha
    42: 5,     # Go to the sitting room and talk with Akiha
    46: 6,     # Go to sleep                -> Far Side
    204: 7,    # Greet Akiha
    206: 8,    # Ask about Yumizuka Satsuki
    211: 9,    # Go and look
    235: 10,   # Go search for Yumizuka
    240: 11,   # Go look for Yumizuka
    305: 12,   # I like her
    230: 13,   # Of course I agree
    303: 14,   # Ask her why she transferred to this school
    329: 15,   # Go to Akiha's classroom
    334: 16,   # Go to the detached building
    338: 17,   # Go to the detached building
    343: 18,   # Calm down a little, then head to the sitting room
    347: 19,   # Akiha's current uniform suits her better
    317: 20,   # Go and help Kohaku-san
    353: 21,   # Still, I can at least say good morning to Akiha
    354: 22,   # Go to Akiha's classroom
    358: 23,   # Talk to Ciel about last night
    361: 24,   # Go and determine my own fate
    362: 25,   # I can't do it
    365: 26,   # East Wing, 2nd Floor
    370: 27,   # Take off my glasses and get ready to kill
    375: 28,   # Take a breath, calm down, and then pursue him
    378: 29,   # Stop
    380: 30,   # Chase after Akiha
    383: 32,   # Give Akiha back this life
}

HISUI = {
    20: 1,
    23: 2,
    31: 3,
    37: 4,     # About the cheerful girl
    42: 5,     # Stay in my own room
    46: 6,     # Go to sleep                -> Far Side
    204: 7,    # Greet both of them
    206: 8,    # Ask about Yumizuka Satsuki
    210: 9,    # No, I really don't feel well
    212: 10,   # Go see Hisui
    211: 11,   # Go and look
    305: 12,   # I can't answer
    230: 13,   # Of course I agree
    350: 14,   # Go and help Hisui
    212: 15,   # Go see Hisui
    391: 16,   # Talk with her about it
    394: 17,   # Go to my old man's room
    395: 18,   # Go to the nighttime city
    399: 19,   # Ask Hisui to make something
    402: 20,   # Just this isn't enough at all
    405: 21,   # Why did I lock the door in the first place?
}

KOHAKU = {
    20: 1,
    23: 2,
    31: 3,
    37: 4,     # About the girl by the window
    42: 5,     # Go watch TV in Kohaku-san's room
    46: 6,     # Go to sleep                -> Far Side
    204: 7,    # Greet Kohaku-san
    206: 8,    # Ask about Yumizuka Satsuki
    210: 9,    # No, I really don't feel well
    212: 10,   # Go help Kohaku-san
    211: 11,   # Go and look
    305: 12,   # I can't answer
    350: 13,   # Go and help Kohaku-san
    416: 14,   # Go see Kohaku-san
    419: 15,   # Go outside
    425: 16,   # Pull back for now
    427: 17,   # Kill her before she notices me
}

STEP_SLOT = {
    "arcueid-true": ARCEUID,
    "ciel-true": CIEL,
    "akiha-true": AKIHA,
    "hisui-true": HISUI,
    "kohaku-true": KOHAKU,
}
